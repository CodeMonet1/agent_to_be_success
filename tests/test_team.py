import json

import pytest
from fastapi.testclient import TestClient

from agent_lab.main import create_app
from test_lessons import run_lesson


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "runs.sqlite3")) as api:
        yield api


@pytest.mark.parametrize("lesson_id", ["L18", "L19"])
def test_team_routes_and_safe_stop(client, lesson_id):
    _, run = run_lesson(client, lesson_id)
    assert run["result"]["status"] == "completed"
    cases = {case["label"]: case for case in run["result"]["cases"]}
    assert "supervisor" in cases["Supervisor"]["metrics"]["调度路径"]
    assert cases["Handoff"]["metrics"]["调度路径"] == "researcher → writer → reviewer"
    assert cases["Supervisor"]["output"] == cases["Handoff"]["output"]
    _, missing = run_lesson(client, lesson_id, scenario="failure")
    assert missing["result"]["status"] == "failed"
    assert all(case["output"] == "未生成草稿" for case in missing["result"]["cases"])


def test_send_preserves_partial_results_and_dedupes(client):
    _, run = run_lesson(client, "L20", scenario="failure")
    raw, merged = run["result"]["cases"]
    assert raw["metrics"]["分支数"] == 3
    assert merged["metrics"]["有效来源"] == 1
    assert merged["output"] == "SRC-01"
    assert any(step["tone"] == "warning" for step in run["steps"])


def test_subgraph_projection(client):
    _, run = run_lesson(client, "L21")
    child, parent = run["result"]["cases"]
    assert "scratch" in json.loads(child["output"])
    assert set(json.loads(parent["output"])) == {"document", "excerpt"}


def test_replan_keeps_evidence_and_consumes_budget(client):
    _, run = run_lesson(client, "L22", max_steps=3)
    fixed, replanned = run["result"]["cases"]
    assert fixed["output"] == "SRC-01"
    assert replanned["output"] == "SRC-01、SRC-02"
    assert replanned["metrics"]["已用步数"] == 3
    _, capped = run_lesson(client, "L22", max_steps=2)
    assert capped["result"]["status"] == "failed"
