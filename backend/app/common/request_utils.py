"""请求解析与运维鉴权共享工具"""
import hmac
import ipaddress
from typing import Optional

from fastapi import Request, status
from fastapi.responses import JSONResponse

from app.config import get_settings


def is_internal_peer(host: str) -> bool:
    """判断直连方是否为内网/回环地址（即部署方自己的反向代理）"""
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    return addr.is_private or addr.is_loopback


def get_client_ip(request: Request) -> str:
    """获取客户端真实IP（仅当直连方是内网反代时才信任 X-Real-IP）。"""
    ip = request.client.host if request.client else "unknown"
    if is_internal_peer(ip):
        real_ip = request.headers.get("X-Real-IP", "").strip()[:45]
        if real_ip:
            return real_ip
    return ip


def verify_ops_token(request: Request, *, require_in_prod_only: bool = False) -> Optional[JSONResponse]:
    """校验运维端点（/metrics、/startup）的访问令牌。

    Returns:
        校验通过返回 None；拒绝访问返回对应的 401/404 JSONResponse。
    """
    settings = get_settings()
    if require_in_prod_only and settings.ENVIRONMENT != "production":
        return None

    if settings.METRICS_ACCESS_TOKEN:
        token = request.headers.get("X-Metrics-Token") or request.query_params.get("token")
        if not token or not hmac.compare_digest(token, settings.METRICS_ACCESS_TOKEN):
            return JSONResponse(
                status_code=status.HTTP_401_UNAUTHORIZED,
                content={"detail": "Invalid metrics token"},
            )
        return None

    if settings.ENVIRONMENT == "production":
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content={"detail": "Not Found"},
        )

    return None
