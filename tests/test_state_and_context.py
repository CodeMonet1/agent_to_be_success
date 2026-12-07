import pytest
from fastapi.testclient import TestClient

from agent_lab.main import create_app
from test_lessons import run_lesson


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "runs.sqlite3")) as api:
        yield api


def test_mcp_stdio_discovery_and_arguments(client):
    _, run = run_lesson(client, "L09")
    assert run["result"]["status"] == "completed"
    assert [step["title"] for step in run["steps"]] == [
        "initialize", "list_tools", "search_sources", "read_source",
    ]
    _, invalid = run_lesson(client, "L09", scenario="invalid")
    assert invalid["result"]["status"] == "failed"
    assert invalid["result"]["cases"][1]["metrics"]["isError"] == "True"


def test_context_preserves_constraints_and_evidence(client):
    _, run = run_lesson(client, "L10")
    naive, selected = run["result"]["cases"]
    assert naive["metrics"]["硬约束保留"] == "否"
    assert selected["metrics"]["硬约束保留"] == "是"
    assert selected["metrics"]["证据保留"] == "是"
    _, run = run_lesson(client, "L10", scenario="under-budget")
    assert run["result"]["status"] == "failed"


def test_checkpoint_recovers_after_app_restart(tmp_path):
    path = tmp_path / "persistent.sqlite3"
    with TestClient(create_app(path)) as client:
        _, paused = run_lesson(client, "L11", scenario="pause")
        _, isolated = run_lesson(client, "L11", scenario="isolate")
        assert isolated["result"]["status"] == "failed"
    snapshot = paused["result"]["cases"][-1]
    assert snapshot["metrics"]["状态"] == "waiting"
    with TestClient(create_app(path)) as client:
        _, resumed = run_lesson(client, "L11", scenario="resume", thread_id=snapshot["metrics"]["thread_id"])
    assert resumed["result"]["cases"][-1]["metrics"]["状态"] == "approved"
    assert resumed["result"]["cases"][-1]["output"] == snapshot["output"]


@pytest.mark.parametrize(("scenario", "value"), [("compare", "引用表格"), ("conflict", "简洁段落"), ("delete", "已删除")])
def test_memory_version_and_owner_isolation(client, scenario, value):
    _, run = run_lesson(client, "L12", scenario=scenario)
    assert run["result"]["cases"][1]["metrics"]["偏好"] == value
    assert run["result"]["cases"][2]["metrics"]["偏好"] == "未找到"
