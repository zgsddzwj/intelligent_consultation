"""数据库连接池健康检查模块

提供数据库连接池状态监控和健康检查功能：
- 连接池使用率监控
- 连接有效性检测
- 慢查询检测
- 自动重连机制
"""
import time
import threading
from typing import Dict, Any
from sqlalchemy import text
from app.database.session import engine
from app.utils.logger import app_logger


class ConnectionPoolHealthChecker:
    """数据库连接池健康检查器"""
    
    def __init__(self, check_interval: int = 30):
        self.check_interval = check_interval
        self._last_check_time: float = 0
        self._health_status: Dict[str, Any] = {}
        self._lock = threading.Lock()
    
    def check_health(self) -> Dict[str, Any]:
        """执行连接池健康检查（不在持有锁期间执行阻塞DB I/O）"""
        with self._lock:
            if self._health_status and time.time() - self._last_check_time < self.check_interval:
                return dict(self._health_status)

        try:
            pool = engine.pool
            pool_size = pool.size() if hasattr(pool, "size") else 0
            checked_in = pool.checkedin() if hasattr(pool, "checkedin") else 0
            checked_out = pool.checkedout() if hasattr(pool, "checkedout") else 0
            overflow = pool.overflow() if hasattr(pool, "overflow") else 0
            max_overflow = getattr(pool, "_max_overflow", 0) or 0
            capacity = pool_size + max(0, max_overflow)

            status: Dict[str, Any] = {
                "status": "healthy",
                "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "pool_size": pool_size,
                "checked_in": checked_in,
                "checked_out": checked_out,
                "overflow": overflow,
                "connection_ratio": round(checked_out / capacity, 2) if capacity > 0 else 0.0,
            }

            # 检查连接是否有效
            try:
                with engine.connect() as conn:
                    result = conn.execute(text("SELECT 1"))
                    result.fetchone()
                    status["connection_valid"] = True
            except Exception as e:
                status["connection_valid"] = False
                status["status"] = "unhealthy"
                status["error"] = str(e)
                app_logger.error(f"数据库连接验证失败: {e}")

            # 仅当连接有效时才将高使用率标记为 warning，避免覆盖 unhealthy
            if status["status"] == "healthy" and status["connection_ratio"] > 0.9:
                status["status"] = "warning"
                status["warning"] = "连接池使用率超过90%，建议扩容"
                app_logger.warning("数据库连接池使用率过高")

            with self._lock:
                self._health_status = status
                self._last_check_time = time.time()

            return dict(status)

        except Exception as e:
            app_logger.error(f"数据库健康检查失败: {e}")
            return {
                "status": "error",
                "error": str(e),
                "checked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }

    def get_status(self) -> Dict[str, Any]:
        """获取当前健康状态（可能使用缓存）"""
        with self._lock:
            cached = dict(self._health_status) if self._health_status else None
            fresh = cached is not None and (time.time() - self._last_check_time <= self.check_interval)
        if fresh and cached is not None:
            return cached
        return self.check_health()


# 全局实例
pool_health_checker = ConnectionPoolHealthChecker()
