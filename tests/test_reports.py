from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from agent_lab.main import create_app
from test_lessons import run_lesson


def session(client):
    return {"Authorization": f"Bearer {client.post('/api/reports/session').json()['token']}"}


def test_reports_auth_revision_concurrent_approval_and_export(tmp_path):
    path = tmp_path / "runs.sqlite3"
    with TestClient(create_app(path)) as client:
        owner, other = session(client), session(client)
        payload = {"question": "怎样交付可追溯的报告？", "sources": ["引用规范.md", "审批规则.md"],
                   "request_id": "same-request-01"}
        report = client.post("/api/reports", headers=owner, json=payload).json()
        report_id = report["id"]
        url = f"/api/reports/{report_id}"
        assert client.get(url).status_code == 401
        assert client.get(url, headers=other).status_code == 404
        assert client.get(f"{url}/export", headers=owner).status_code == 409
        assert client.post("/api/reports", headers=owner, json=payload).json()["id"] == report_id
        body = report["body"] + "\n\n人工修订内容。"
        invalid = client.put(f"{url}/draft", headers=owner, json={"version": 1, "text": "不存在的引用 [99]"})
        assert invalid.status_code == 422
        assert client.put(f"{url}/draft", headers=owner, json={"version": 1, "text": body}).json()["version"] == 2

    with TestClient(create_app(path)) as client:
        assert client.get(url, headers=owner).json()["state"] == "pending"
        assert client.post(f"{url}/decision", headers=owner, json={"version": 1, "approved": True}).status_code == 409

        def approve(_):
            return client.post(f"{url}/decision", headers=owner, json={"version": 2, "approved": True})

        with ThreadPoolExecutor(max_workers=4) as pool:
            responses = list(pool.map(approve, range(4)))
        assert all(response.status_code == 200 for response in responses)
        assert all(response.json()["approval_version"] == 2 for response in responses)
        assert client.get(f"{url}/export", headers=owner).text == body.strip()
        assert client.get(f"{url}/export", headers=other).status_code == 404


@pytest.mark.parametrize(("lesson", "title"), [
    ("L26", "后端资源授权对照"), ("L27", "版本绑定与幂等审批"), ("L28", "任务租约与取消恢复"),
    ("L29", "路由与降级记录"), ("L30", "并发写入与交付实验"), ("L31", "研究架构对照"), ("L32", "研究报告交付验证"),
])
def test_ops_and_capstone_default_routes(tmp_path, lesson, title):
    with TestClient(create_app(tmp_path / "runs.sqlite3")) as client:
        _, run = run_lesson(client, lesson)
        assert run["result"]["title"] == title
        assert run["result"]["status"] == "completed"


def test_tasks_cannot_be_claimed_after_cancel(tmp_path):
    with TestClient(create_app(tmp_path / "runs.sqlite3")) as client:
        _, run = run_lesson(client, "L28", scenario="failure")
        assert run["result"]["cases"][0]["metrics"]["重新领取"] == 0
        assert run["result"]["cases"][1]["metrics"]["终止状态"] == "cancelled"
        _, run = run_lesson(client, "L30", scenario="failure")
        assert [case["metrics"]["不同任务 ID"] for case in run["result"]["cases"]] == [1, 1, 1]


def test_report_uploaded_sources_are_private_and_versioned(tmp_path):
    with TestClient(create_app(tmp_path / "runs.sqlite3")) as client:
        owner, other = session(client), session(client)
        name = "private.md"
        def upload(text):
            return client.post("/api/reports/sources", headers=owner,
                               files={"file": (name, f"# 证据\n{text}".encode(), "text/markdown")})
        assert upload("第一版内容。").status_code == 200
        assert name in client.get("/api/reports/sources", headers=owner).json()
        assert name not in client.get("/api/reports/sources", headers=other).json()
        design = {"question": "证据里写了什么？", "sources": [name], "request_id": "private-request"}
        assert client.post("/api/reports", headers=other, json=design).status_code == 422
        first = client.post("/api/reports", headers=owner, json=design).json()
        assert first["evidence"][0]["text"] == "第一版内容。"
        assert upload("第二版内容。").status_code == 200
        second = client.post("/api/reports", headers=owner,
                             json={**design, "request_id": "private-update"}).json()
        assert second["evidence"][0]["version"] != first["evidence"][0]["version"]
        assert client.get(f"/api/reports/{first['id']}", headers=owner).json()["evidence"] == first["evidence"]


def test_live_report_checks_citations_and_records_mode(tmp_path, monkeypatch):
    from agent_lab.models import Generation

    class Model:
        async def generate(self, messages, **kwargs):
            yield "", Generation(text="引用须包括文档位置。[1]", finish_reason="stop")

    monkeypatch.setattr("agent_lab.report_api.make_model", Model)
    with TestClient(create_app(tmp_path / "runs.sqlite3")) as client:
        response = client.post("/api/reports", headers=session(client), json={
            "question": "核对引用", "sources": ["引用规范.md"], "request_id": "live-request-id", "mode": "live",
        })
        assert response.status_code == 200
        result = response.json()
        assert result["mode"] == "live"
        assert result["body"].startswith("引用须包括文档位置。[1]")
        assert "引用规范.md" in result["body"]
