import json

import pytest
from fastapi.testclient import TestClient

from agent_lab.main import create_app
from test_lessons import run_lesson


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "workflow.sqlite3")) as api:
        yield api


def test_state_graph_runs_real_nodes(client):
    _, run = run_lesson(client, "L04")
    assert [step["title"] for step in run["steps"]][-2:] == ["read", "draft"]
    assert run["result"]["cases"][0]["output"] == run["result"]["cases"][1]["output"]
    _, missing = run_lesson(client, "L04", scenario="missing")
    assert missing["result"]["status"] == "failed"
    assert not any(step["title"] == "draft" for step in missing["steps"])


def test_parallel_reducers_and_message_ids(client):
    _, run = run_lesson(client, "L05")
    conflict, merge, messages = run["result"]["cases"]
    assert conflict["metrics"]["写入结果"] == "InvalidUpdateError"
    assert merge["metrics"]["保留来源数"] == 2
    assert messages["metrics"]["add_messages"] == 1


def test_routing_budget(client):
    _, run = run_lesson(client, "L06", max_attempts=2)
    before, after = run["result"]["cases"]
    assert before["metrics"]["终止状态"] == "budget_exhausted"
    assert after["metrics"]["终止状态"] == "evidence_ready"
    _, run = run_lesson(client, "L06", max_attempts=5, scenario="budget")
    after = run["result"]["cases"][1]
    assert after["metrics"]["实际检索次数"] == 5
    assert after["metrics"]["终止状态"] == "budget_exhausted"


@pytest.mark.parametrize(("scenario", "status"), [
    ("compare", "answered"), ("invalid", "answered"),
    ("failure", "evidence_missing"), ("duplicate", "duplicate_call"),
])
def test_tool_loop_outcomes(client, scenario, status):
    _, run = run_lesson(client, "L07", scenario=scenario)
    assert all(case["metrics"]["终止状态"] == status for case in run["result"]["cases"])
    titles = [step["title"] for step in run["steps"]]
    if scenario == "duplicate":
        assert titles.count("search_sources") == 2  # One call per implementation.
    else:
        assert "read_source" in titles


@pytest.mark.parametrize(("scenario", "count", "status"), [("compare", 4, "completed"), ("interrupted", 2, "failed")])
def test_sse_framing_and_outcomes(client, scenario, count, status):
    response = client.post("/api/lessons/L08/runs", json={"settings": {"scenario": scenario, "interval_ms": 25}})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    frames = [frame.splitlines() for frame in response.text.strip().split("\n\n")]
    events = [json.loads(data.removeprefix("data: ")) for _, data in frames]
    assert all(frame[0] == f"event: {event['type']}" for event, frame in zip(events, frames))
    assert sum(event["type"] == "chunk" for event in events) == count
    assert events[-1]["run"]["result"]["status"] == status
