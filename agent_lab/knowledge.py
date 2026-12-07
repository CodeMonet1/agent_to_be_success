import hashlib
import io
import math
import os
import re
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5

from llama_index.core.schema import TextNode
from pypdf import PdfReader
from qdrant_client import QdrantClient, models
from rank_bm25 import BM25Okapi


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def lex(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+|[\u3400-\u9fff]+", text.lower())
    return [term for word in words for term in (
        [word] if not re.match(r"[\u3400-\u9fff]", word)
        else list(word) + [word[i:i + 2] for i in range(len(word) - 1)]
    )]


def parse(name: str, raw: bytes) -> list[tuple[str, str]]:
    if name.lower().endswith(".pdf"):
        reader = PdfReader(io.BytesIO(raw))
        if len(reader.pages) > 30:
            raise ValueError("教学实验最多读取 30 页")
        extracted = [(f"第 {index} 页", page.extract_text().strip()) for index, page in enumerate(reader.pages, 1)]
        return [(location, text) for location, text in extracted if text]
    if Path(name).suffix.lower() not in (".md", ".txt"):
        raise ValueError("支持 Markdown、文本和带文本层的 PDF")
    sections = []
    title, start = "正文", 1
    body = []
    for index, line in enumerate(raw.decode("utf-8-sig").splitlines(), 1):
        match = re.match(r"^#{1,6}\s+(.*)", line) if name.lower().endswith(".md") else None
        if match:
            if body and "".join(body).strip():
                sections.append((f"{title} · 行 {start}", "\n".join(body).strip()))
            title, start, body = match[1], index + 1, []
        else:
            body.append(line)
    if body and "".join(body).strip():
        sections.append((f"{title} · 行 {start}", "\n".join(body).strip()))
    return sections


def nodes_for(name: str, raw: bytes) -> list[TextNode]:
    source_id = digest(name.encode())[:16]
    version = digest(raw)
    result = []
    for location, text in parse(name, raw):
        for offset in range(0, len(text), 480):
            position = f"{location} · 字符 {offset + 1}"
            node_id = str(uuid5(NAMESPACE_URL, f"{source_id}:{version}:{position}"))
            result.append(TextNode(id_=node_id, text=text[offset:offset + 480],
                                   metadata={"source_id": source_id, "version": version, "location": position, "name": name}))
    if not result:
        raise ValueError("没有可解析文字")
    return result


class Library:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as connection, connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS sources (
                    name TEXT NOT NULL, version TEXT NOT NULL, content BLOB NOT NULL,
                    PRIMARY KEY (name, version)
                )
                """)
            connection.execute("""
                CREATE TABLE IF NOT EXISTS current_versions (
                    name TEXT PRIMARY KEY, version TEXT NOT NULL
                )
                """)
            yield connection

    def ingest(self, name: str, raw: bytes) -> tuple[list[TextNode], bool]:
        nodes = nodes_for(name, raw)
        version = nodes[0].metadata["version"]
        with self.connect() as connection:
            inserted = connection.execute("INSERT OR IGNORE INTO sources VALUES (?, ?, ?)",
                                          (name, version, raw)).rowcount
            connection.execute(
                "INSERT INTO current_versions VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET version=excluded.version",
                (name, version),
            )
        return nodes, bool(inserted)

    def version(self, name: str, version: str) -> list[TextNode]:
        with self.connect() as connection:
            row = connection.execute("SELECT content FROM sources WHERE name=? AND version=?",
                                     (name, version)).fetchone()
        return nodes_for(name, row[0]) if row else []

    def latest(self, name: str) -> list[TextNode]:
        with self.connect() as connection:
            row = connection.execute("""
                SELECT sources.content FROM sources
                JOIN current_versions AS current USING (name, version) WHERE sources.name=?
                """, (name,)).fetchone()
        return nodes_for(name, row[0]) if row else []

    def all_names(self, prefix: str) -> list[str]:
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT name FROM current_versions WHERE substr(name, 1, ?) = ? ORDER BY name",
                (len(prefix), prefix),
            ).fetchall()
        return [row[0] for row in rows]


CORPUS = {
    "引用规范.md": "# 引用\n引用须包含来源编号、文档版本和段落位置。核查结论是否能由原文支持。",
    "审批规则.md": "# 审批\n研究报告须经人工批准。更改稿件内容后重新提交审批，只能导出批准的版本。",
    "重试配置.md": "# 重试\n配置项 MAX_RETRIES 当前设置为 1，超过次数后进入失败状态。",
    "重试手册.md": "# 重试\n运行手册说明最多允许 2 次重试，未写明与当前配置是否同步。",
    "检索记录.md": "# 检索\n混合检索同时执行关键词和向量召回，融合后保留来源位置与版本。",
}


def default_corpus() -> list[TextNode]:
    return [node for name, text in CORPUS.items() for node in nodes_for(name, text.encode())]


def hash_vector(text: str) -> list[float]:
    vector = [0.0] * 96
    for token in lex(text):
        value = int(digest(token.encode())[:8], 16)
        vector[value % len(vector)] += 1 if value & 256 else -1
    norm = math.sqrt(sum(value * value for value in vector))
    return [value / norm for value in vector] if norm else vector


@dataclass(frozen=True)
class SemanticConfig:
    url: str
    embedding: str
    reranker: str

    @property
    def name(self) -> str:
        return f"{self.embedding} + {self.reranker}"


def semantic_config() -> SemanticConfig | None:
    url = os.getenv("LAB_QDRANT_URL")
    if not url or find_spec("sentence_transformers") is None:
        return None
    return SemanticConfig(url, os.getenv("LAB_BGE_MODEL", "BAAI/bge-small-zh-v1.5"),
                          os.getenv("LAB_BGE_RERANKER", "BAAI/bge-reranker-base"))


@lru_cache(maxsize=2)
def embedding_model(name: str):
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(name, device="cpu")


@lru_cache(maxsize=2)
def reranker_model(name: str):
    from sentence_transformers import CrossEncoder
    return CrossEncoder(name, device="cpu")


class Retriever:
    def __init__(self, nodes: list[TextNode], semantic: SemanticConfig | None = None):
        self.nodes = {node.id_: node for node in nodes}
        self.semantic = semantic
        self.corpus = [lex(node.text) or ["空"] for node in nodes]
        self.bm25 = BM25Okapi(self.corpus)

    def encode(self, texts: list[str]) -> list[list[float]]:
        if self.semantic:
            return embedding_model(self.semantic.embedding).encode(texts, normalize_embeddings=True).tolist()
        return [hash_vector(text) for text in texts]

    @contextmanager
    def collection(self):
        client = QdrantClient(url=self.semantic.url, timeout=10) if self.semantic else QdrantClient(":memory:")
        name = f"learning_{uuid4().hex}"
        values = self.encode([node.text for node in self.nodes.values()])
        try:
            client.create_collection(name, vectors_config=models.VectorParams(size=len(values[0]), distance=models.Distance.COSINE))
            try:
                client.upsert(name, [models.PointStruct(id=key, vector=vector, payload=node.metadata)
                                     for (key, node), vector in zip(self.nodes.items(), values, strict=True)], wait=True)
                yield client, name
            finally:
                client.delete_collection(name)
        finally:
            client.close()

    def vector(self, query: str, client, name: str, source: str = "") -> list[tuple[str, float]]:
        query_filter = models.Filter(must=[models.FieldCondition(key="name", match=models.MatchValue(value=source))]) if source else None
        return [(str(point.id), point.score) for point in client.query_points(
            name, query=self.encode([query])[0], limit=4, query_filter=query_filter,
        ).points]

    def hybrid(self, query: str, client, name: str) -> dict[str, list[tuple[str, float]]]:
        dense = self.vector(query, client, name)
        sparse = sorted(zip(self.nodes, self.bm25.get_scores(lex(query)), strict=True),
                        key=lambda item: -item[1])[:4]
        fused: dict[str, float] = {}
        for candidates in [dense, sparse]:
            for rank, (key, _) in enumerate(candidates, 1):
                fused[key] = fused.get(key, 0) + 1 / (60 + rank)
        combined = sorted(fused.items(), key=lambda item: -item[1])[:4]
        if self.semantic:
            pairs = [(query, self.nodes[key].text) for key, _ in combined]
            scores = reranker_model(self.semantic.reranker).predict(pairs).tolist()
            reranked = sorted(zip((key for key, _ in combined), scores, strict=True),
                              key=lambda item: -item[1])[:3]
        else:
            terms = set(lex(query))
            reranked = sorted(((key, len(terms.intersection(lex(self.nodes[key].text)))) for key, _ in combined),
                              key=lambda item: -item[1])[:3]
        return {"BM25": sparse, "向量召回": dense, "RRF": combined, "重排序": reranked}
