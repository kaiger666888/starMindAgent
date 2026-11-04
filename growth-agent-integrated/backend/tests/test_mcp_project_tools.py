"""MCP 工程/路线 4 工具测试（P6 Task 5，MH-5）：httpx MockTransport 全 hermetic 零网络。

- import_project：目录→local JSON 上传 + 轮询至 done + route 摘要；zip→multipart；
  非目录非 zip → 报错文案
- get_project_status 透传；get_project_route 压缩输出 + 404 error 文案
- start_route_level 照 ask 模式收口 SSE（_consume_sse 罐头）
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
import pytest

pytest.importorskip("mcp")   # 无 mcp 包 → 显式 skip（SUMMARY 报告 skip 状态）

MCP_DIR = Path(__file__).resolve().parents[2] / "mcp-server"
sys.path.insert(0, str(MCP_DIR))
import server as mcp_server  # noqa: E402  （sys.path 注入后导入被测模块）


def _mock_http(monkeypatch, handler) -> None:
    """把 mcp_server._http 换成 MockTransport 客户端（base_url 任意，路径分派罐头）。"""
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(mcp_server, "_http",
                        lambda: httpx.AsyncClient(transport=transport,
                                                  base_url="http://mock"))


ROUTE_CANNED = {
    "route_id": "r-1", "planner": "llm", "rationale": "x",
    "project_id": "pid-1",
    "levels": [
        {"level_index": 1, "title": "L1", "status": "passed",
         "checkpoint": {"score": 2, "total": 3, "started_slots": [0, 1, 2]},
         "suggest_remediation": False, "fading": {"active": False, "based_on": []},
         "questions": [{"index": 0, "qa_id": "qa-1", "checked": True}]},
        {"level_index": 2, "title": "L2", "status": "active",
         "checkpoint": {"score": 0, "total": 3, "started_slots": [0]},
         "suggest_remediation": True, "fading": {"active": False, "based_on": []},
         "questions": [{"index": 0, "qa_id": "qa-2", "checked": False}]},
    ],
    "progress": {"levels_passed": 1, "levels_total": 4},
}


# ---------------------------------------------------------------------------
# import_project
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_import_project_local_dir(monkeypatch, tmp_path):
    """目录 → import-project-local JSON body 含 path/user_id；轮询 202→done；附 route 摘要。"""
    state = {"polls": 0, "bodies": []}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/learning/import-project-local":
            state["bodies"].append(json.loads(request.content.decode()))
            return httpx.Response(202, json={"project_id": "pid-1",
                                             "material_id": "mid-1",
                                             "status": "pending"})
        if path == "/learning/projects/pid-1/status":
            state["polls"] += 1
            if state["polls"] == 1:
                return httpx.Response(202, json={"project_id": "pid-1",
                                                 "status": "planning", "stats": {}})
            return httpx.Response(200, json={"project_id": "pid-1", "status": "done",
                                             "stats": {"concept_count": 7}})
        if path == "/learning/projects/pid-1/route":
            return httpx.Response(200, json=ROUTE_CANNED)
        return httpx.Response(404, json={"detail": f"unmocked {path}"})

    _mock_http(monkeypatch, handler)
    out = json.loads(await mcp_server.import_project(str(tmp_path), user_id="u-1"))
    assert state["bodies"][0]["path"] == str(tmp_path)
    assert state["bodies"][0]["user_id"] == "u-1"
    assert state["polls"] == 2                       # 202 → done 两跳
    assert out["project_id"] == "pid-1"
    assert out["status"] == "done"
    assert out["concept_count"] == 7
    assert out["route"] == {"planner": "llm", "levels_passed": 1, "levels_total": 4}


@pytest.mark.asyncio
async def test_import_project_zip_multipart(monkeypatch, tmp_path):
    """.zip 文件 → multipart 上传（Content-Type 含 multipart/form-data 与文件名）。"""
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/learning/import-project":
            seen["content_type"] = request.headers.get("content-type", "")
            seen["user_id"] = request.url.params.get("user_id")
            body = request.content.decode(errors="ignore")
            seen["filename_in_body"] = "mini.zip" in body
            return httpx.Response(202, json={"project_id": "pid-zip",
                                             "material_id": "mid-2",
                                             "status": "pending"})
        if path == "/learning/projects/pid-zip/status":
            return httpx.Response(200, json={"project_id": "pid-zip", "status": "done",
                                             "stats": {"concept_count": 3}})
        if path == "/learning/projects/pid-zip/route":
            return httpx.Response(404, json={"detail": "route not ready"})
        return httpx.Response(404, json={"detail": f"unmocked {path}"})

    _mock_http(monkeypatch, handler)
    zip_path = tmp_path / "mini.zip"
    zip_path.write_bytes(b"PK\x03\x04-fake-zip-bytes")
    out = json.loads(await mcp_server.import_project(str(zip_path), user_id="u-2"))
    assert "multipart/form-data" in seen["content_type"]
    assert seen["user_id"] == "u-2"
    assert seen["filename_in_body"] is True
    assert out["status"] == "done"
    assert out["route"] is None                      # 404 → route=null（合法态）


@pytest.mark.asyncio
async def test_import_project_rejects_bad_path(monkeypatch):
    """非目录非 .zip → 工具内报错文案，不发任何 HTTP。"""
    calls: list = []

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        calls.append(request.url.path)
        return httpx.Response(500, json={"detail": "should not be called"})

    _mock_http(monkeypatch, handler)
    out = json.loads(await mcp_server.import_project("Z:/no/such/thing.txt"))
    assert out == {"error": "path must be a directory or .zip file"}
    assert calls == []


# ---------------------------------------------------------------------------
# status / route 透传与压缩
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_get_project_status_passthrough(monkeypatch):
    """status 端点透传 json（原样）。"""
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/learning/projects/pid-9/status"
        return httpx.Response(200, json={"project_id": "pid-9", "status": "failed",
                                         "error": "boom", "stats": {}})

    _mock_http(monkeypatch, handler)
    out = json.loads(await mcp_server.get_project_status("pid-9"))
    assert out == {"project_id": "pid-9", "status": "failed", "error": "boom", "stats": {}}


@pytest.mark.asyncio
async def test_get_project_route_compact(monkeypatch):
    """route 压缩输出（levels 摘要 + progress）；404 → error + hint 文案。"""
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/learning/projects/pid-1/route":
            return httpx.Response(200, json=ROUTE_CANNED)
        if request.url.path == "/learning/projects/pid-404/route":
            return httpx.Response(404, json={"detail": "route not ready"})
        return httpx.Response(404, json={"detail": f"unmocked {request.url.path}"})

    _mock_http(monkeypatch, handler)
    out = json.loads(await mcp_server.get_project_route("pid-1"))
    assert out["route_id"] == "r-1"
    assert out["planner"] == "llm"
    assert out["progress"] == {"levels_passed": 1, "levels_total": 4}
    assert [l["level_index"] for l in out["levels"]] == [1, 2]
    assert out["levels"][0]["status"] == "passed"
    assert out["levels"][0]["questions_checked"] == 1
    assert out["levels"][1]["suggest_remediation"] is True

    out404 = json.loads(await mcp_server.get_project_route("pid-404"))
    assert out404["error"] == "route not ready"
    assert "planning" in out404["hint"]
    assert "levels" not in out404


# ---------------------------------------------------------------------------
# start_route_level（SSE 收口）
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_start_route_level_closes_sse(monkeypatch):
    """POST start → qa_id → _consume_sse 罐头收口 → answer/concept_names。"""
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/learning/projects/pid-1/route/levels/1/start":
            assert json.loads(request.content.decode())["question_index"] == 0
            return httpx.Response(200, json={"qa_id": "qa-9", "question": "mini-repo 是什么？"})
        return httpx.Response(404, json={"detail": f"unmocked {request.url.path}"})

    async def _fake_sse(path: str) -> dict:
        assert path == "/qa/qa-9/stream"
        return {"answer": "mini-repo 是一个最小示例工程。", "concepts": [
            {"concept_id": "c1", "canonical_name": "工程结构"}],
            "search_sources": [], "status": "done", "error": None}

    _mock_http(monkeypatch, handler)
    monkeypatch.setattr(mcp_server, "_consume_sse", _fake_sse)
    out = json.loads(await mcp_server.start_route_level("pid-1", 1))
    assert out == {"qa_id": "qa-9", "level_index": 1, "question": "mini-repo 是什么？",
                   "answer": "mini-repo 是一个最小示例工程。",
                   "concept_names": ["工程结构"]}
    assert "error" not in out


@pytest.mark.asyncio
async def test_start_route_level_surfaces_409(monkeypatch):
    """409（前置未满足）→ BackendError → 工具返回 error 文案（detail 透出）。"""
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/route/levels/2/start")
        return httpx.Response(409, json={"detail": "prerequisite not met"})

    _mock_http(monkeypatch, handler)
    out = json.loads(await mcp_server.start_route_level("pid-1", 2))
    assert "prerequisite not met" in out["error"]
