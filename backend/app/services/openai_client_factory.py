"""OpenAI兼容客户端统一工厂

收敛散落在 LLMService、视觉模型、Embedder 等处的 OpenAI/AsyncOpenAI
客户端创建逻辑：Higress 网关模式与直连模式的配置解析只在此实现一次。
"""
import threading
from typing import Any, Dict, Optional

from app.config import get_settings
from app.services.higress_client import higress_client
from app.utils.logger import app_logger

settings = get_settings()

# endpoint_type -> 缓存的客户端实例（sync/async 分开缓存）
_clients: Dict[tuple, Any] = {}
_clients_lock = threading.Lock()


def resolve_openai_client_config(
    endpoint_type: str,
    timeout: float,
    max_retries: int,
) -> Dict[str, Any]:
    """解析OpenAI兼容客户端配置（Higress网关优先，未启用时直连硅基流动）"""
    if higress_client.enabled:
        gateway_config = higress_client.get_openai_client_config(endpoint_type)
        if gateway_config:
            app_logger.info(
                f"OpenAI客户端走Higress网关({endpoint_type}): base_url={gateway_config.get('base_url')}"
            )
            return {
                "api_key": settings.SILICONFLOW_API_KEY,
                "base_url": gateway_config["base_url"],
                "timeout": gateway_config.get("timeout", timeout),
                "max_retries": gateway_config.get("max_retries", max_retries),
                "default_headers": gateway_config.get("default_headers"),
            }
    return {
        "api_key": settings.SILICONFLOW_API_KEY,
        "base_url": settings.SILICONFLOW_BASE_URL,
        "timeout": timeout,
        "max_retries": max_retries,
        "default_headers": None,
    }


def create_openai_client(
    endpoint_type: str,
    timeout: float = 30,
    max_retries: int = 2,
    async_mode: bool = False,
):
    """按当前网关/直连配置创建一个OpenAI兼容客户端（不缓存）"""
    from openai import AsyncOpenAI, OpenAI

    config = resolve_openai_client_config(endpoint_type, timeout, max_retries)
    headers = config.get("default_headers")
    kwargs: Dict[str, Any] = {
        "api_key": config["api_key"],
        "base_url": config["base_url"],
        "timeout": config["timeout"],
        "max_retries": config["max_retries"],
    }
    if headers:
        kwargs["default_headers"] = headers

    client_cls = AsyncOpenAI if async_mode else OpenAI
    return client_cls(**kwargs)


def get_cached_openai_client(
    endpoint_type: str,
    timeout: float = 30,
    max_retries: int = 2,
    async_mode: bool = False,
):
    """获取进程内单例客户端（线程安全懒加载，跨调用复用连接池）

    缓存键为 (endpoint_type, async_mode)，超时/重试参数仅在首次创建时生效。
    """
    key = (endpoint_type, async_mode)
    if key not in _clients:
        with _clients_lock:
            if key not in _clients:
                _clients[key] = create_openai_client(
                    endpoint_type, timeout, max_retries, async_mode
                )
    return _clients[key]
