import json

from fastapi.testclient import TestClient

from agent_lab.main import create_app
from test_lessons import run_lesson


def test_dataset_split_and_regression(tmp_path):
    with TestClient(create_app(tmp_path / "runs.sqlite3")) as client:
        _, dev = run_lesson(client, "L23")
        _, acceptance = run_lesson(client, "L24", split="acceptance", scenario="regression")
    dev_rows = json.loads(dev["result"]["cases"][-1]["output"])
    accepted_rows = json.loads(acceptance["result"]["cases"][-1]["output"])
    assert len(dev_rows) == 40 and len(accepted_rows) == 20
    assert {row["id"] for row in dev_rows}.isdisjoint({row["id"] for row in accepted_rows})
    assert dev["result"]["cases"][1]["metrics"]["Recall@K"] > 0
    assert acceptance["result"]["cases"][1]["metrics"]["Recall@K"] == 0
    assert any(row["failure"] for row in accepted_rows)


def test_trace_failure_stops_before_compose(tmp_path):
    with TestClient(create_app(tmp_path / "runs.sqlite3")) as client:
        _, run = run_lesson(client, "L25", scenario="failure")
    assert run["result"]["status"] == "failed"
    assert [event["title"] for event in run["steps"]] == ["parse", "retrieve"]
    assert run["result"]["cases"][-1]["metrics"]["输入或输出数量"] == 0
