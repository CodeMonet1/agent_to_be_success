import json
import os
from contextlib import nullcontext
from dataclasses import dataclass
from importlib.util import find_spec
from pathlib import Path
from time import perf_counter
from typing import Literal

from pydantic import BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool

from agent_lab.knowledge import Retriever, default_corpus, digest
from agent_lab.labs.async_read import trace

DATASET = Path(__file__).parent.parent / "guides" / "eval-cases.jsonl"


class EvalInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Literal["compare", "regression"] = "compare"
    split: Literal["dev", "acceptance"] = "dev"


class TraceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Literal["compare", "failure"] = "compare"


def offline_suite(params: EvalInput):
    raw = DATASET.read_bytes()
    items = [item for item in map(json.loads, raw.decode().splitlines()) if item["split"] == params.split]
    nodes = default_corpus()
    retriever = Retriever(nodes)
    rows = []
    with retriever.collection() as (client, name):
        retriever.hybrid(items[0]["question"], client, name)  # Warm up before measuring.
        start = perf_counter()
        for item in items:
            rank = retriever.hybrid(item["question"], client, name)
            documents = {node.metadata["name"]: node.text for node in nodes}
            baseline = [retriever.nodes[key].metadata["name"] for key, _ in rank["向量召回"][:1]]
            selected = [retriever.nodes[key].metadata["name"] for key, _ in rank["重排序"][:3]]
            if params.scenario == "regression":
                selected = []
            gold = set(item["gold"])
            found = sorted(gold.intersection(selected))
            tool = "read_source" if selected else None
            rows.append({**item, "baseline": baseline, "selected": selected, "reference_matches": found,
                         "actual_tool": tool, "tool_arguments": {"source": selected[0]} if selected else {},
                         "output": " ".join(documents[source] for source in selected), "failure":
                         "" if set(found) == gold else "未召回全部标注证据"})
        elapsed = round((perf_counter() - start) * 1000)
    corpus = digest("\n".join(node.text for node in nodes).encode())[:12]
    return rows, digest(raw)[:12], corpus, elapsed


def ranking_metrics(rows: list[dict], key: str) -> dict:
    with_evidence = [row for row in rows if row["gold"]]
    recalls = []
    reciprocal = []
    for row in with_evidence:
        gold = set(row["gold"])
        values = row[key]
        recalls.append(len(gold.intersection(values)) / len(gold))
        reciprocal.append(next((1 / rank for rank, value in enumerate(values, 1) if value in gold), 0))
    return {"Recall@K": round(sum(recalls) / len(recalls), 3), "MRR": round(sum(reciprocal) / len(reciprocal), 3),
            "有标注证据的样本数": len(with_evidence)}


async def evaluate(params: EvalInput, _model, *, introductory: bool):
    rows, dataset_version, corpus_version, elapsed = await run_in_threadpool(offline_suite, params)
    metrics = ranking_metrics(rows, "selected")
    yield trace("载入固定标注集", f"{params.split} · {len(rows)} 条 · {dataset_version}")
    yield trace("预热后运行", f"{elapsed} ms · 本机模拟哈希向量")
    coverage = sum(set(row["gold"]) <= set(row["selected"]) for row in rows if row["gold"])
    missed = [row for row in rows if row["failure"]]
    rule_match = sum(row["actual_tool"] == row["expected_tool"] for row in rows)
    yield trace("核查证据", f"全部标注证据命中 {coverage} 条 · 失败 {len(missed)} 条",
                "warning" if missed else "normal")
    result = [
        {"label": "向量 Top-1 基线", "metrics": ranking_metrics(rows, "baseline")},
        {"label": "混合检索 Top-3", "metrics": {**metrics, "工具规则命中": f"{rule_match}/{len(rows)}"}},
        {"label": "实验配置", "metrics": {"数据集版本": dataset_version, "语料版本": corpus_version,
                                       "样本数": len(rows), "测量时间": f"{elapsed} ms",
                                       "运行模式": "offline/hash", "评分规则": "retrieval-v1"}},
        {"label": "逐样本结果", "metrics": {"记录数": len(rows)}, "output": json.dumps(rows, ensure_ascii=False, indent=2)},
    ]
    title = "回归实验报告" if introductory else "RAG 与 Agent 评测结果"
    yield {"type": "result", "title": title,
           "status": "completed" if params.scenario == "compare" else "failed", "cases": result,
           "note": "保留集有独立题目，但共享语料且部分题意相近。自动指标只衡量检索与示例工具规则，语义支持度尚需评审。"}


async def run_regression(params: EvalInput, model):
    async for event in evaluate(params, model, introductory=True):
        yield event


async def run_metrics(params: EvalInput, model):
    async for event in evaluate(params, model, introductory=False):
        yield event


@dataclass(frozen=True)
class TraceService:
    name: str = "Langfuse"


def trace_service() -> TraceService | None:
    keys = os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY")
    return TraceService() if keys and find_spec("langfuse") is not None else None


def measure_trace(params: TraceInput, service):
    if service:
        from langfuse import get_client
        client = get_client()
        root = client.start_as_current_observation(name="L25-teaching-run", as_type="span")
    else:
        root = nullcontext()
    spans = []
    with root as root_span:
        for name in ("parse", "retrieve", "compose"):
            if name == "compose" and params.scenario == "failure":
                break
            context = client.start_as_current_observation(name=name, as_type="span") if service else nullcontext()
            with context as child:
                started = perf_counter()
                if name == "parse":
                    corpus = default_corpus()
                    count = len(corpus)
                elif name == "retrieve":
                    retriever = Retriever(corpus)
                    with retriever.collection() as (local, collection):
                        count = 0 if params.scenario == "failure" else len(retriever.vector("引用版本", local, collection))
                else:
                    count = len(corpus[0].text)
                elapsed = round((perf_counter() - started) * 1000, 3)
                spans.append((name, elapsed, count))
                if child:
                    child.update(output={"elapsed_ms": elapsed, "count": count})
        external_id = root_span.trace_id if service else ""
    if service:
        client.flush()
    return spans, external_id


async def run_trace(params: TraceInput, service):
    spans, external_id = await run_in_threadpool(measure_trace, params, service)
    for name, elapsed, count in spans:
        yield trace(name, f"{elapsed} ms · 数量 {count}", "warning" if not count else "normal")
    cases = [{"label": name, "metrics": {"实测耗时": f"{elapsed} ms", "输入或输出数量": count}}
             for name, elapsed, count in spans]
    if external_id:
        cases.append({"label": "Langfuse", "metrics": {"Trace ID": external_id, "记录内容": "固定样例数量和耗时"}})
    yield {"type": "result", "title": "执行轨迹与失败归因",
           "status": "completed" if params.scenario == "compare" else "failed", "cases": cases,
           "note": "故障归因：检索候选为空，生成未运行。" if params.scenario == "failure" else
           "耗时来自本机实际执行。无生成模型调用，Token 与费用未测。"}
