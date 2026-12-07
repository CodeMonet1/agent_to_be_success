import base64
import io

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from agent_lab.main import create_app
from test_lessons import run_lesson


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "runs.sqlite3")) as api:
        yield api


def test_ingest_version_dedup_and_upload(client):
    _, run = run_lesson(client, "L13")
    first, duplicate, latest, old = run["result"]["cases"]
    assert first["metrics"]["片段 ID"] == duplicate["metrics"]["片段 ID"] == old["metrics"]["片段 ID"]
    assert duplicate["metrics"]["新版本写入"] == "否"
    assert latest["metrics"]["版本"] != old["metrics"]["版本"]
    payload = base64.b64encode("# 验收\n中文段落。".encode()).decode()
    _, run = run_lesson(client, "L13", file_name="验证.md", file_content=payload)
    assert run["result"]["cases"][0]["output"] == "中文段落。"
    assert "file_content" not in run["settings"]
    _, blank = run_lesson(client, "L13", scenario="invalid")
    assert blank["result"]["status"] == "failed"


def test_vector_crud_and_filter(client):
    _, run = run_lesson(client, "L14")
    limited = run["result"]["cases"][1]
    assert limited["metrics"]["候选数"] == 1
    assert limited["metrics"]["验证更新"] == "是"
    assert limited["metrics"]["验证删除"] == "是"
    assert "审批规则.md" in limited["output"]
    _, empty = run_lesson(client, "L14", scenario="empty")
    assert empty["result"]["cases"][1]["metrics"]["候选数"] == 0


def test_ingest_text_layer_pdf(client):
    writer = PdfWriter()
    page = writer.add_blank_page(width=600, height=800)
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({
            NameObject("/F1"): DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")}),
        }),
    })
    content = DecodedStreamObject()
    content.set_data(b"BT /F1 12 Tf 40 750 Td (Approved reports are versioned.) Tj ET")
    page[NameObject("/Contents")] = content
    stream = io.BytesIO()
    writer.write(stream)
    _, run = run_lesson(client, "L13", file_name="evidence.pdf", file_content=base64.b64encode(stream.getvalue()).decode())
    first = run["result"]["cases"][0]
    assert first["output"] == "Approved reports are versioned."
    assert "第 1 页" in first["metrics"]["位置"]


def test_hybrid_and_empty_query(client):
    _, run = run_lesson(client, "L15")
    assert [case["label"] for case in run["result"]["cases"]] == ["BM25", "向量召回", "RRF", "重排序"]
    _, empty = run_lesson(client, "L15", query="？")
    assert empty["result"]["status"] == "failed"


@pytest.mark.parametrize(("scenario", "count", "label"), [
    ("compare", 2, "跨资料"), ("no-answer", 0, "证据不足"), ("conflict", 2, "来源冲突"),
])
def test_evidence_outcomes(client, scenario, count, label):
    _, run = run_lesson(client, "L16", scenario=scenario)
    assert len(run["evidence"]["sources"]) == count
    assert run["result"]["cases"][1]["metrics"]["样例判定"] == label


def test_wiki_detects_stale_topic(client):
    _, fresh = run_lesson(client, "L17")
    assert fresh["result"]["status"] == "completed"
    _, stale = run_lesson(client, "L17", scenario="stale")
    assert stale["result"]["status"] == "failed"
    assert stale["steps"][-1]["detail"] == "过时主题：引用"
