"""综合回归测试：覆盖审计收尾 17 项优化的核心行为"""
import asyncio
import threading
import time
import pytest


def test_rbac_extract_role_from_current_user_dict():
    """rbac._extract_role_from_kwargs 应兼容 current_user dict 与 UserRole"""
    from app.common.rbac import _extract_role_from_kwargs
    from app.models.user import UserRole

    assert _extract_role_from_kwargs({"current_user": {"role": "admin"}}) is UserRole.ADMIN
    assert _extract_role_from_kwargs({"user_role": "doctor"}) is UserRole.DOCTOR
    assert _extract_role_from_kwargs({"user_role": UserRole.ADMIN}) is UserRole.ADMIN
    assert _extract_role_from_kwargs({}) is UserRole.PATIENT


def test_resource_pool_runs_factory_outside_lock_and_stops_fast():
    """ResourcePool 并发创建不死锁且 ResourceMonitor.stop() 可立即唤醒退出"""
    from app.infrastructure.resource_manager import ResourcePool, ResourceMonitor

    pool = ResourcePool("test", max_size=2)
    closed = []

    class _Res:
        def __init__(self, idx):
            self.idx = idx

        def close(self):
            closed.append(self.idx)

    r1 = pool.get("a", lambda: _Res(1))
    assert pool.get("a", lambda: _Res(99)) is r1
    pool.get("b", lambda: _Res(2))
    pool.get("c", lambda: _Res(3))
    assert closed == [1]

    monitor = ResourceMonitor(interval=60.0)
    monitor.register_pool(pool)
    monitor.start()
    t0 = time.monotonic()
    monitor.stop()
    assert time.monotonic() - t0 < 2.0


def test_encryption_singleton_is_thread_safe():
    """get_encryption 在多线程下应返回同一实例"""
    from app.common.encryption import get_encryption

    instances = []
    threads = [threading.Thread(target=lambda: instances.append(get_encryption())) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len({id(i) for i in instances}) == 1


def test_retriever_expand_query_dedups_and_summarizes_chinese():
    """Retriever.expand_query 应保序去重且摘要支持无空格中文"""
    from app.knowledge.rag.retriever import Retriever

    r = Retriever.__new__(Retriever)
    r._synonyms = {"高血压": ["hypertension"]}
    expanded = r.expand_query("高血压怎么治疗")
    assert expanded[0] == "高血压怎么治疗"
    assert len(expanded) == len(set(expanded))
    assert "hypertension怎么治疗" in expanded

    long_text = ("无关前缀信息" * 60) + "高血压患者需要注意低盐饮食和规律监测血压" + ("无关后缀信息" * 60)
    summary = r._generate_summary(long_text, "高血压饮食", max_length=120)
    assert "高血压" in summary


def test_validators_sanitize_truncates_before_regex():
    """sanitize_user_input 应在正则前截断超长文本"""
    from app.utils.validators import sanitize_user_input

    result = sanitize_user_input("a" * 6000 + "<script>alert(1)</script>", max_length=100)
    assert len(result) == 100
    assert "<script>" not in result


def test_request_validator_sanitize_body_handles_uppercase_header():
    """sanitize_request_body 应大小写不敏感匹配 application/json"""
    from app.api.middleware.request_validator import sanitize_request_body

    raw = b'{"message": "<script>x</script>hello"}'
    cleaned = asyncio.run(sanitize_request_body(raw, "APPLICATION/JSON; charset=utf-8"))
    assert b"<script>" not in cleaned
    assert b"hello" in cleaned
