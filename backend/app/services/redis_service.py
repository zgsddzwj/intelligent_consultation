"""优化的Redis服务 - 支持连接池、智能重连、异步客户端

兼容 redis-py 5.x API，同时提供同步和异步双客户端，
为 FastAPI 异步路由提供原生非阻塞 Redis 操作。
"""
import redis
import redis.asyncio as aioredis
import json
from typing import Optional, Any, Dict
from redis.connection import ConnectionPool
from app.config import get_settings
from app.utils.logger import app_logger

settings = get_settings()

# TTL哨兵：区分"调用方未传ttl"与"显式传None表示永久存储"
_DEFAULT_TTL = object()


class RedisServiceOptimized:
    """优化的Redis服务类 - 支持同步/异步双客户端、连接池、智能重连、健康检查"""
    
    def __init__(self):
        self.redis_url = settings.REDIS_URL or "redis://localhost:6379/0"
        self.pool: Optional[ConnectionPool] = None
        self.async_pool: Optional[aioredis.ConnectionPool] = None
        self.client: Optional[redis.Redis] = None
        self.async_client: Optional[aioredis.Redis] = None
        self._max_retries = 3
        self._retry_delay = 1.0
        self.enabled = False
        self._init_pool()
        
    def _init_pool(self):
        """初始化连接池（同步+异步）"""
        try:
            # 同步连接池配置
            self.pool = redis.ConnectionPool.from_url(
                self.redis_url,
                max_connections=20,
                socket_connect_timeout=3,
                socket_timeout=3,
                socket_keepalive=True,
                socket_keepalive_options={
                    1: 1,  # TCP_KEEPIDLE
                    2: 1,  # TCP_KEEPINTVL
                    3: 3,  # TCP_KEEPCNT
                } if hasattr(redis.connection, 'TCP_KEEPIDLE') else None,
                retry_on_timeout=True,
                health_check_interval=30,
                decode_responses=True,
                encoding="utf-8",
            )
            self.client = redis.Redis(connection_pool=self.pool)
            
            # 异步连接池配置（为 FastAPI 异步路由提供非阻塞操作）
            self.async_pool = aioredis.ConnectionPool.from_url(
                self.redis_url,
                max_connections=20,
                socket_connect_timeout=3,
                socket_timeout=3,
                socket_keepalive=True,
                retry_on_timeout=True,
                health_check_interval=30,
                decode_responses=True,
                encoding="utf-8",
            )
            self.async_client = aioredis.Redis(connection_pool=self.async_pool)
            
            # 测试同步连接
            self.client.ping()
            self.enabled = True
            app_logger.info(f"✓ Redis连接池初始化成功（同步+异步）: {self.redis_url}")
        except Exception as e:
            app_logger.error(f"✗ Redis连接池初始化失败: {e}")
            self.pool = None
            self.client = None
            self.async_pool = None
            self.async_client = None
            self.enabled = False
    
    def _ensure_connection(self) -> bool:
        """确保客户端可用（不做前置PING——连接池+health_check_interval已负责保活）"""
        if not self.client:
            self._init_pool()
        return self.client is not None
    
    def get(self, key: str) -> Optional[str]:
        """获取值"""
        if not self._ensure_connection():
            return None
        
        try:
            return self.client.get(key)
        except redis.RedisError as e:
            app_logger.error(f"Redis GET错误 [{key}]: {e}")
            return None
    
    async def async_get(self, key: str) -> Optional[str]:
        """异步获取值（适用于 FastAPI 异步路由；断连时按需尝试重连）"""
        if not self.async_client:
            import asyncio
            await asyncio.to_thread(self._ensure_connection)
        if not self.async_client:
            return None
        
        try:
            return await self.async_client.get(key)
        except redis.RedisError as e:
            app_logger.error(f"Redis ASYNC GET错误 [{key}]: {e}")
            return None
    
    def set(self, key: str, value: Any, ttl: Optional[int] = _DEFAULT_TTL) -> bool:
        """设置值

        TTL语义：
        - ttl 未传 → 使用默认缓存TTL（REDIS_CACHE_TTL）
        - ttl=None → 永久存储
        - ttl=N   → 过期N秒
        """
        if not self._ensure_connection():
            return False

        try:
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False)

            if ttl is _DEFAULT_TTL:
                ttl = getattr(settings, 'REDIS_CACHE_TTL', 3600)
            if ttl is None:
                self.client.set(key, value)
            else:
                self.client.setex(key, ttl, value)
            return True
        except redis.RedisError as e:
            app_logger.error(f"Redis SET错误 [{key}]: {e}")
            return False
    
    async def async_set(self, key: str, value: Any, ttl: Optional[int] = _DEFAULT_TTL) -> bool:
        """异步设置值（适用于 FastAPI 异步路由；断连时按需尝试重连）"""
        if not self.async_client:
            import asyncio
            await asyncio.to_thread(self._ensure_connection)
        if not self.async_client:
            return False

        try:
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False)

            if ttl is _DEFAULT_TTL:
                ttl = getattr(settings, 'REDIS_CACHE_TTL', 3600)
            if ttl is None:
                await self.async_client.set(key, value)
            else:
                await self.async_client.setex(key, ttl, value)
            return True
        except redis.RedisError as e:
            app_logger.error(f"Redis ASYNC SET错误 [{key}]: {e}")
            return False
    
    def delete(self, key: str) -> bool:
        """删除键"""
        if not self._ensure_connection():
            return False
        
        try:
            return bool(self.client.delete(key))
        except redis.RedisError as e:
            app_logger.error(f"Redis DELETE错误 [{key}]: {e}")
            return False
    
    def delete_pattern(self, pattern: str) -> int:
        """删除匹配模式的所有键（SCAN 迭代，避免 KEYS 阻塞）"""
        if not self._ensure_connection():
            return 0

        try:
            deleted = 0
            batch: list = []
            for key in self.client.scan_iter(match=pattern, count=200):
                batch.append(key)
                if len(batch) >= 200:
                    deleted += self.client.delete(*batch)
                    batch.clear()
            if batch:
                deleted += self.client.delete(*batch)
            return deleted
        except redis.RedisError as e:
            app_logger.error(f"Redis PATTERN DELETE错误 [{pattern}]: {e}")
            return 0
    
    def exists(self, key: str) -> bool:
        """检查键是否存在"""
        if not self._ensure_connection():
            return False
        
        try:
            return bool(self.client.exists(key))
        except redis.RedisError as e:
            app_logger.error(f"Redis EXISTS错误 [{key}]: {e}")
            return False
    
    def get_json(self, key: str) -> Optional[Dict]:
        """获取JSON值"""
        value = self.get(key)
        if value:
            try:
                return json.loads(value)
            except json.JSONDecodeError as e:
                app_logger.error(f"JSON解析错误 [{key}]: {e}")
                return None
        return None
    
    def set_json(self, key: str, value: dict, ttl: Optional[int] = _DEFAULT_TTL) -> bool:
        """设置JSON值（TTL语义同 set）"""
        return self.set(key, value, ttl)
    
    def incr(self, key: str, increment: int = 1) -> Optional[int]:
        """原子递增"""
        if not self._ensure_connection():
            return None
        
        try:
            return self.client.incrby(key, increment)
        except redis.RedisError as e:
            app_logger.error(f"Redis INCR错误 [{key}]: {e}")
            return None
    
    def ttl(self, key: str) -> int:
        """获取键的剩余TTL（秒）"""
        if not self._ensure_connection():
            return -1
        
        try:
            return self.client.ttl(key)
        except redis.RedisError as e:
            app_logger.error(f"Redis TTL错误 [{key}]: {e}")
            return -1
    
    def expire(self, key: str, seconds: int) -> bool:
        """设置键过期时间"""
        if not self._ensure_connection():
            return False
        
        try:
            return bool(self.client.expire(key, seconds))
        except redis.RedisError as e:
            app_logger.error(f"Redis EXPIRE错误 [{key}]: {e}")
            return False
    
    def health_check(self) -> Dict[str, Any]:
        """获取健康检查详情"""
        if not self.client:
            return {"status": "unhealthy", "reason": "未初始化"}
        
        try:
            info = self.client.info('server')
            return {
                "status": "healthy",
                "version": info.get('redis_version'),
                "uptime_seconds": info.get('uptime_in_seconds'),
                "connected_clients": info.get('connected_clients'),
                "used_memory_mb": info.get('used_memory') / 1024 / 1024 if info.get('used_memory') else 0,
            }
        except redis.RedisError as e:
            return {"status": "unhealthy", "reason": str(e)}
    
    def flush_all(self) -> bool:
        """清空所有数据（仅用于开发/测试）"""
        if not self._ensure_connection():
            return False
        
        try:
            self.client.flushall()
            app_logger.warning("Redis: 已清空所有数据")
            return True
        except redis.RedisError as e:
            app_logger.error(f"Redis FLUSH_ALL错误: {e}")
            return False
    
    def close(self):
        """关闭连接池（同步+异步）"""
        if self.pool:
            self.pool.disconnect()
            app_logger.info("Redis同步连接池已关闭")
        if self.async_pool:
            # 异步连接池需要在事件循环中关闭
            try:
                import asyncio
                try:
                    loop = asyncio.get_running_loop()
                    loop.create_task(self.async_pool.disconnect())
                except RuntimeError:
                    # 无运行中事件循环（同步关闭场景），临时起一个完成断连
                    asyncio.run(self.async_pool.disconnect())
            except Exception as e:
                app_logger.debug(f"Redis异步连接池关闭跳过: {e}")
            app_logger.info("Redis异步连接池已关闭")


# 全局Redis服务实例
redis_service = RedisServiceOptimized()
