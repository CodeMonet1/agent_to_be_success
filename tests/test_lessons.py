import json

import pytest
from fastapi.testclient import TestClient

from agent_lab.main import create_app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr("agent_lab.main.make_model", lambda: None)
    with TestClient(create_app(tmp_path / "runs.sqlite3")) as api:
        yield api


def run_lesson(client, lesson_id, **settings):
    response = client.post(f"/api/lessons/{lesson_id}/runs", json={"settings": settings})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/x-ndjson")
    events = [json.loads(line) for line in response.iter_lines()]
    assert events[0]["type"] == "start"
    assert events[-1]["type"] == "done"
    return events, events[-1]["run"]


def test_catalog_and_guides(client):
    stages = client.get("/api/curriculum").json()["stages"]
    assert [stage["id"] for stage in stages] == list("ABCDEFGH")
    lessons = [lesson for stage in stages for lesson in stage["lessons"]]
    assert [lesson["id"] for lesson in lessons] == [f"L{index:02}" for index in range(1, 33)]
    assert [lesson["id"] for lesson in lessons if lesson["available"]] == [f"L{index:02}" for index in range(1, 33)]
    for lesson in lessons:
        detail = client.get(f"/api/lessons/{lesson['id']}").json()
        assert detail["lesson"] == lesson
        if lesson["available"]:
            assert len(detail["guide"]["exercises"]) == 2
            assert len(detail["guide"]["interview"]) == 3
            assert detail["guide"]["references"]
        else:
            assert detail["guide"] is None


@pytest.mark.parametrize(("scenario", "event"), [("timeout", "读取超时"), ("cancel", "读取已取消")])
def test_async_failures(client, scenario, event):
    events, run = run_lesson(client, "L01", scenario=scenario, delay_a=40, delay_b=60)
    assert any(step.get("title") == event for step in events)
    assert run["mode"] == "offline"
    assert [case["label"] for case in run["result"]["cases"]][:2] == ["串行读取", "并发读取"]
    history = client.get("/api/lessons/L01/runs?mode=offline").json()
    assert history[0] == run
    assert client.get("/api/lessons/L01/runs?mode=live").json() == []


def test_input_validation_and_live_gate(client):
    assert client.post("/api/lessons/L01/runs", json={"settings": {"delay_a": 1}}).status_code == 422
    assert client.post("/api/lessons/L02/runs", json={"mode": "live", "settings": {}}).status_code == 409
    assert client.post("/api/lessons/L33/runs", json={"settings": {}}).status_code == 404


def test_model_budget_and_truncation(client):
    events, run = run_lesson(client, "L02", max_tokens=16)
    assert any(event["type"] == "chunk" for event in events)
    assert run["result"]["cases"][1]["metrics"]["结束原因"] == "length"
    events, run = run_lesson(client, "L02", scenario="over-budget")
    assert all(event["type"] != "chunk" for event in events)
    assert run["result"]["status"] == "failed"


@pytest.mark.parametrize(("case", "status"), [
    ("direct", "supported"), ("insufficient", "insufficient"), ("conflict", "conflict"),
])
def test_structured_drafts(client, case, status):
    events, run = run_lesson(client, "L03", case=case, scenario="repair")
    assert any(event["type"] == "evidence" for event in events)
    baseline, revised = run["result"]["cases"]
    assert baseline["metrics"]["Schema 和引用"] == "失败"
    assert json.loads(revised["output"])["status"] == status
    assert len(revised["attempts"]) == 2
    assert revised["attempts"][0]["error"]
    assert not revised["attempts"][1]["error"]


def test_structured_stops_when_retry_budget_exhausted(client):
    _, run = run_lesson(client, "L03", scenario="exhausted")
    assert run["result"]["status"] == "failed"
    assert len(run["result"]["cases"][1]["attempts"]) == 2
