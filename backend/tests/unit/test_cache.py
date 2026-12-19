"""缓存功能测试"""
import pytest
from app.infrastructure.cache import cache_result, CacheManager, local_cache


def test_cache_result_decorator(mock_redis):
    """测试缓存装饰器"""
    local_cache.clear()
    mock_redis.flushdb()
    call_count = 0
    
    @cache_result(ttl=60)
    def expensive_function(x, y):
        nonlocal call_count
        call_count += 1
        return x + y
    
    # 第一次调用，应该执行函数
    result1 = expensive_function(1, 2)
    assert result1 == 3
    assert call_count == 1
    
    # 第二次调用，应该从缓存获取
    result2 = expensive_function(1, 2)
    assert result2 == 3
    assert call_count == 1  # 不应该再次执行


def test_cache_manager(mock_redis):
    """测试缓存管理器"""
    local_cache.clear()
    mock_redis.flushdb()
    # 设置缓存
    CacheManager.set("test_key", {"data": "value"}, ttl=60)
    
    # 获取缓存
    result = CacheManager.get("test_key")
    assert result == {"data": "value"}
    
    # 删除缓存
    CacheManager.delete("test_key")
    result = CacheManager.get("test_key")
    assert result is None


def test_ttl_lru_cache_pattern_invalidation():
    """TTLLRUCache 应支持按原始 tag 模式失效及 ttl=0 不缓存"""
    from app.infrastructure.ttl_lru import TTLLRUCache

    cache = TTLLRUCache(max_size=10, default_ttl=60)
    cache.set("hash1", {"v": 1}, tag="MATCH (d:Disease) RETURN d")
    cache.set("hash2", {"v": 2}, tag="MATCH (s:Symptom) RETURN s")
    cache.set("zero", {"v": 3}, ttl=0)

    assert cache.get("zero") is None
    assert cache.invalidate_pattern("Disease") == 1
    assert cache.get("hash1") is None
    assert cache.get("hash2") == {"v": 2}


def test_multilayer_cache_l2_scalar_unwrap(monkeypatch):
    """MultiLayerCacheService 写入非 dict 值到 L2 后读取应准确还原"""
    from app.services import cache_service as mod

    store = {}

    class _FakeRedis:
        def set_json(self, key, value, ttl=None):
            store[key] = value

        def get_json(self, key):
            return store.get(key)

        def delete(self, key):
            store.pop(key, None)
            return True

    monkeypatch.setattr(mod, "redis_service", _FakeRedis())
    svc = mod.MultiLayerCacheService(enable_l1=True, enable_l2=True)
    svc.set("ns", "greeting", "ok")
    svc.l1_cache.clear()
    assert svc.get("ns", "greeting") == "ok"


def test_sanitize_input_case_insensitive():
    """sanitize_input 应大小写不敏感地移除危险模式"""
    from app.utils.security import sanitize_input

    cleaned = sanitize_input("<SCRIPT>alert(1)</SCRIPT>JAVASCRIPT:void(0)")
    assert "script" not in cleaned.lower()
    assert "javascript:" not in cleaned.lower()


def test_verify_signature_does_not_burn_nonce_on_bad_sig():
    """签名错误时不应消费 nonce（防止未认证请求污染防重放表）"""
    import time
    from app.utils.security import verify_request_signature, replay_protection

    ts = str(int(time.time()))
    nonce = "test-nonce-order-check"
    assert verify_request_signature("POST", "/api/x", "{}", ts, nonce, "bad-sig", "secret") is False
    assert replay_protection.is_valid(nonce, int(ts)) is True

