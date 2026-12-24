"""Embedder 客户端复用测试"""
import app.services.openai_client_factory as openai_client_factory
from app.knowledge.rag.embedder import Embedder


def test_embedder_client_reused_across_instances(monkeypatch):
    """多个 Embedder 实例应共享同一个 OpenAI 客户端（复用连接池，单例收敛在客户端工厂）"""
    created = []

    class _FakeOpenAI:
        def __init__(self, **kwargs):
            created.append(self)

    monkeypatch.setattr("openai.OpenAI", _FakeOpenAI)
    monkeypatch.setattr(openai_client_factory, "_clients", {})
    e1 = Embedder(enable_cache=False)
    e2 = Embedder(enable_cache=False)
    c1 = e1._get_client()
    c2 = e2._get_client()
    assert c1 is c2
    assert len(created) == 1


def test_embedder_caches_completed_batches_on_later_failure(monkeypatch):
    """后续批次失败时，前序已成功嵌入的批次仍应写入缓存以便下次复用"""
    embedder = Embedder(enable_cache=True)
    embedder._api_available = True
    embedder.BATCH_SIZE = 2

    cache_store = {}
    monkeypatch.setattr(embedder, "_get_cached", lambda t: cache_store.get(t))
    monkeypatch.setattr(embedder, "_set_cached", lambda t, v: cache_store.__setitem__(t, v))

    calls = 0

    def _fake_retry(batch):
        nonlocal calls
        calls += 1
        if calls == 1:
            return [[0.1, 0.2], [0.3, 0.4]]
        raise RuntimeError("transient error")

    monkeypatch.setattr(embedder, "_embed_with_retry", _fake_retry)
    result = embedder.embed(["doc1", "doc2", "doc3"])
    assert result == []
    assert cache_store == {"doc1": [0.1, 0.2], "doc2": [0.3, 0.4]}
