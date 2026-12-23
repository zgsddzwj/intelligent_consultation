"""API 安全加固、异步化与缺陷修复回归单元测试（无需外部服务）"""
import io
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException, UploadFile
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.datastructures import Headers

from app.common.exceptions import ExternalServiceException, ValidationException


def _make_upload_file(filename: str, content: bytes, content_type: str = "image/jpeg") -> UploadFile:
    return UploadFile(
        file=io.BytesIO(content),
        filename=filename,
        headers=Headers({"content-type": content_type}),
    )


class TestImageAnalysisOptimizations:
    """图片分析 Cypher 修复、上传有界读取与诊断字段规范化回归"""

    def test_query_kg_for_findings_uses_relationship_variable(self, monkeypatch):
        """非化验单图谱关联查询必须对关系变量 rel 调用 type(rel)，而非节点 r"""
        from app.api.v1 import image_analysis
        from app.knowledge.graph import neo4j_client

        captured_queries = []

        class _FakeNeo4j:
            def execute_query(self, query, params):
                captured_queries.append((query, params))
                return [{"disease": "肺炎", "rel_type": "HAS_SYMPTOM", "related": "咳嗽"}]

        monkeypatch.setattr(neo4j_client, "get_neo4j_client", lambda: _FakeNeo4j())

        refs = image_analysis._query_kg_for_findings("xray", [{"item": "肺部阴影"}])
        assert len(refs) == 1
        assert len(captured_queries) == 1
        cypher, params = captured_queries[0]
        assert "-[rel:" in cypher
        assert "type(rel)" in cypher
        assert "type(r)" not in cypher
        assert params == {"name": "肺部阴影"}

    @pytest.mark.asyncio
    async def test_read_and_validate_image_bounds_size_and_detects_magic_mime(self):
        """超过 5MB 的图片只读取 5MB+1 字节即拒绝，且正常图片按魔数识别真实 MIME"""
        from app.api.v1 import image_analysis

        oversized = _make_upload_file(
            "big.jpg", b"\xff\xd8\xff" + b"0" * (image_analysis.MAX_IMAGE_UPLOAD_SIZE + 1024), "image/jpeg"
        )
        with pytest.raises(HTTPException) as exc_info:
            await image_analysis._read_and_validate_image(oversized)
        assert exc_info.value.status_code == 400

        # Content-Type 声称 image/jpeg，但魔数为 PNG，应纠正为 image/png
        png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
        png_file = _make_upload_file("mislabelled.jpg", png_bytes, "image/jpeg")
        data, mime = await image_analysis._read_and_validate_image(png_file)
        assert data == png_bytes
        assert mime == "image/png"

    @pytest.mark.asyncio
    async def test_diagnose_from_image_clamps_confidence_and_normalizes_risk(self, monkeypatch):
        """多模态诊断应对 confidence 限幅 [0, 1] 并将非法 risk_level 归一化为 low"""
        from app.api.v1 import image_analysis

        fake_llm_output = json.dumps(
            {
                "image_type": "xray",
                "image_type_confidence": 1.85,
                "findings": [],
                "summary": "示例摘要",
                "recommendations": ["随访观察"],
                "risk_level": "extreme_invalid",
            }
        )
        monkeypatch.setattr(image_analysis, "_call_vision_model", lambda *_args, **_kwargs: fake_llm_output)
        monkeypatch.setattr(image_analysis, "_query_kg_for_findings", lambda *_args, **_kwargs: [])

        file = _make_upload_file("chest.png", b"\x89PNG\r\n\x1a\n" + b"x" * 16, "image/png")
        resp = await image_analysis.diagnose_from_image(file=file)
        assert resp.image_type_confidence == 1.0
        assert resp.risk_level == "low"


class TestKnowledgeApiOptimizations:
    """知识库文档上传加固、参数边界与异步查询回归"""

    def test_search_and_visualization_request_bounds(self):
        from app.api.v1.knowledge import GraphVisualizationRequest, SearchRequest

        with pytest.raises(ValidationError):
            SearchRequest(query="", top_k=5)
        with pytest.raises(ValidationError):
            SearchRequest(query="高血压", top_k=100)
        with pytest.raises(ValidationError):
            GraphVisualizationRequest(depth=10)

        valid_search = SearchRequest(query="高血压", top_k=10)
        assert valid_search.top_k == 10
        assert GraphVisualizationRequest(depth=3).depth == 3

    @pytest.mark.asyncio
    async def test_upload_document_rejects_bad_filename_extension_and_empty_file(self):
        from app.api.v1.knowledge import upload_document

        fake_db = MagicMock()
        editor = {"user_id": 1, "role": "admin"}

        # 空文件名
        with pytest.raises(HTTPException) as exc1:
            await upload_document(
                file=_make_upload_file("", b"hello", "text/plain"),
                db=fake_db,
                current_user=editor,
            )
        assert exc1.value.status_code == 400

        # 非白名单后缀
        with pytest.raises(HTTPException) as exc2:
            await upload_document(
                file=_make_upload_file("malware.exe", b"MZ", "application/octet-stream"),
                db=fake_db,
                current_user=editor,
            )
        assert exc2.value.status_code == 400

        # 空文件
        with pytest.raises(HTTPException) as exc3:
            await upload_document(
                file=_make_upload_file("empty.txt", b"", "text/plain"),
                db=fake_db,
                current_user=editor,
            )
        assert exc3.value.status_code == 400

    @pytest.mark.asyncio
    async def test_query_knowledge_graph_validates_params_and_runs_async(self, monkeypatch):
        from app.api.v1.knowledge import GraphQueryRequest, query_knowledge_graph
        from app.knowledge.graph import neo4j_client

        # 缺少必填参数 -> 400
        with pytest.raises(HTTPException) as exc_info:
            await query_knowledge_graph(GraphQueryRequest(operation="get_disease_info", parameters={}))
        assert exc_info.value.status_code == 400

        # 正常查询通过线程池返回结果
        fake_neo4j = MagicMock()
        fake_neo4j.execute_query.return_value = [{"d": {"name": "阿司匹林"}}]
        monkeypatch.setattr(neo4j_client, "get_neo4j_client", lambda: fake_neo4j)

        res = await query_knowledge_graph(
            GraphQueryRequest(operation="get_drug_info", parameters={"drug_name": "阿司匹林"})
        )
        assert res["operation"] == "get_drug_info"
        assert res["result"] == [{"d": {"name": "阿司匹林"}}]


class TestAdminApiOptimizations:
    """管理后台参数校验、自删保护、LIKE 转义与 CSV 注入防护回归"""

    def test_like_escape_and_csv_sanitization(self):
        from app.api.v1.admin import _escape_like, _sanitize_csv_cell

        assert _escape_like(r"100%_test\a") == r"100\%\_test\\a"
        assert _sanitize_csv_cell("=SUM(A1:A2)") == "'=SUM(A1:A2)"
        assert _sanitize_csv_cell("+cmd|' /C calc'!A0") == "'+cmd|' /C calc'!A0"
        assert _sanitize_csv_cell("-2+3") == "'-2+3"
        assert _sanitize_csv_cell("@SUM(1+1)") == "'@SUM(1+1)"
        assert _sanitize_csv_cell("normal_user") == "normal_user"

    def test_strict_request_schemas(self):
        from app.api.v1.admin import ExportReportRequest, UserBatchActionRequest

        with pytest.raises(ValidationError):
            UserBatchActionRequest(user_ids=[1], action="promote")

        with pytest.raises(ValidationError):
            ExportReportRequest(format="xml", sections=["users"])

        with pytest.raises(ValidationError):
            ExportReportRequest(format="csv", sections=["unknown_section"])

        with pytest.raises(ValidationError):
            ExportReportRequest(format="csv", sections=[])

    def test_admin_self_protection(self):
        from app.api.v1.admin import (
            UserBatchActionRequest,
            UserUpdateRequest,
            batch_action_users,
            delete_user,
            update_user,
        )

        fake_db = MagicMock()
        admin_user = {"user_id": 7, "role": "admin"}

        with pytest.raises(ValidationException):
            delete_user(user_id=7, db=fake_db, current_user=admin_user)

        with pytest.raises(ValidationException):
            update_user(
                user_id=7,
                update=UserUpdateRequest(is_active=False),
                db=fake_db,
                current_user=admin_user,
            )

        with pytest.raises(ValidationException):
            update_user(
                user_id=7,
                update=UserUpdateRequest(role="patient"),
                db=fake_db,
                current_user=admin_user,
            )

        with pytest.raises(ValidationException):
            batch_action_users(
                request=UserBatchActionRequest(user_ids=[2, 7], action="delete"),
                db=fake_db,
                current_user=admin_user,
            )


class TestHealthAndAgentsOptimizations:
    """健康检查缓存 503 状态码、并行就绪探针与 Agent 异常脱敏回归"""

    @pytest.mark.asyncio
    async def test_cached_unhealthy_health_check_returns_503_without_internal_field(self):
        from app.api.v1 import health

        cache_key = "health_standard"
        original_entry = health._HEALTH_CACHE.get(cache_key)
        try:
            with health._HEALTH_CACHE_LOCK:
                health._HEALTH_CACHE[cache_key] = {
                    "status": "unhealthy",
                    "version": "3.4.0",
                    "environment": "testing",
                    "timestamp": "2026-01-01T00:00:00Z",
                    "uptime_seconds": 10,
                    "response_time_ms": 1.2,
                    "check_depth": "standard",
                    "components": {"database": {"status": "unhealthy"}},
                    "cached": False,
                    "_cached_at": time.time(),
                }

            resp = await health.health_check(depth="standard")
            assert isinstance(resp, JSONResponse)
            assert resp.status_code == 503
            body = json.loads(resp.body)
            assert body["cached"] is True
            assert "_cached_at" not in body
        finally:
            with health._HEALTH_CACHE_LOCK:
                if original_entry is None:
                    health._HEALTH_CACHE.pop(cache_key, None)
                else:
                    health._HEALTH_CACHE[cache_key] = original_entry

    @pytest.mark.asyncio
    async def test_readiness_probe_concurrent_checks(self, monkeypatch):
        from app.api.v1 import health
        from app.infrastructure import health_probes

        monkeypatch.setattr(health_probes, "probe_postgresql", AsyncMock(return_value={"status": "healthy"}))
        monkeypatch.setattr(health_probes, "probe_redis", AsyncMock(return_value={"status": "healthy"}))
        ok = await health.readiness_probe()
        assert ok == {"status": "ready"}

        monkeypatch.setattr(health_probes, "probe_redis", AsyncMock(return_value={"status": "unhealthy"}))
        not_ready = await health.readiness_probe()
        assert isinstance(not_ready, JSONResponse)
        assert not_ready.status_code == 503

    @pytest.mark.asyncio
    async def test_invoke_agent_sanitizes_internal_error(self, monkeypatch):
        from app.api.v1 import agents

        def _boom(_input_data):
            raise RuntimeError("secret_internal_db_password_leak")

        fake_agent = SimpleNamespace(process=_boom)
        monkeypatch.setattr(agents, "_get_agent_or_raise_async", AsyncMock(return_value=fake_agent))

        with pytest.raises(ExternalServiceException) as exc_info:
            await agents.invoke_agent("doctor", agents.InvokeAgentRequest(input_data={"q": "hi"}))
        assert "secret_internal_db_password_leak" not in exc_info.value.message
