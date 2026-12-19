"""统一依赖健康检查探针

作为 main.py、/api/v1/health、/api/v1/admin 的唯一探针来源，
消除多处重复实现与判定规则不一致（如 HIGRESS_ENABLED 下的 LLM 探测）。
"""
import asyncio
import time
from typing import Any, Dict

from sqlalchemy import text

from app.config import get_settings


def probe_llm_sync() -> Dict[str, Any]:
    """轻量级 LLM 配置健康检查（兼容直连硅基流动与 Higress 网关）"""
    settings = get_settings()
    if settings.HIGRESS_ENABLED:
        return {
            "status": "healthy",
            "provider": "higress",
            "gateway_url": settings.HIGRESS_GATEWAY_URL,
            "model": settings.SILICONFLOW_MODEL,
        }
    if settings.LLM_PROVIDER == "siliconflow" and (settings.SILICONFLOW_API_KEY or "").strip():
        return {
            "status": "healthy",
            "provider": "siliconflow",
            "model": settings.SILICONFLOW_MODEL,
        }
    if settings.LLM_PROVIDER == "openai" and (getattr(settings, "OPENAI_API_KEY", "") or "").strip():
        return {
            "status": "healthy",
            "provider": "openai",
            "model": getattr(settings, "OPENAI_MODEL", None),
        }
    return {"status": "unhealthy", "error": "LLM未配置"}


def probe_postgresql_sync() -> Dict[str, Any]:
    """PostgreSQL 同步探针"""
    from app.database.session import engine

    start = time.time()
    with engine.connect() as conn:
        conn.execute(text("SELECT 1"))
    return {
        "status": "healthy",
        "response_time_ms": round((time.time() - start) * 1000, 2),
    }


def probe_redis_sync() -> Dict[str, Any]:
    """Redis 同步探针"""
    from app.services.redis_service import redis_service

    start = time.time()
    info = redis_service.health_check()
    if not isinstance(info, dict):
        return {"status": "healthy" if info else "unhealthy"}
    return {
        **info,
        "response_time_ms": round((time.time() - start) * 1000, 2),
    }


def probe_neo4j_sync() -> Dict[str, Any]:
    """Neo4j 同步探针"""
    from app.knowledge.graph.neo4j_client import get_neo4j_client

    start = time.time()
    health = get_neo4j_client().health_check()
    if not isinstance(health, dict):
        return {"status": "healthy" if health else "unhealthy"}
    return {
        **health,
        "response_time_ms": round((time.time() - start) * 1000, 2),
    }


def probe_milvus_sync() -> Dict[str, Any]:
    """Milvus 同步探针"""
    from app.services.milvus_service import get_milvus_service

    start = time.time()
    info = get_milvus_service().health_check()
    if not isinstance(info, dict):
        return {"status": "healthy" if info else "unhealthy"}
    return {
        **info,
        "response_time_ms": round((time.time() - start) * 1000, 2),
    }


async def probe_postgresql() -> Dict[str, Any]:
    return await asyncio.to_thread(probe_postgresql_sync)


async def probe_redis() -> Dict[str, Any]:
    return await asyncio.to_thread(probe_redis_sync)


async def probe_neo4j() -> Dict[str, Any]:
    return await asyncio.to_thread(probe_neo4j_sync)


async def probe_milvus() -> Dict[str, Any]:
    return await asyncio.to_thread(probe_milvus_sync)


async def probe_llm() -> Dict[str, Any]:
    return probe_llm_sync()
