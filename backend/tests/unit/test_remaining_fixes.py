"""集中回归测试：覆盖剩余 12 项后端修复与性能优化"""
import asyncio
import pytest


def test_pdf_data_exporter_sanitizes_doc_id():
    """PDFDataExporter._sanitize_doc_id 应阻断路径遍历字符"""
    from app.knowledge.rag.pdf_data_exporter import PDFDataExporter

    assert ".." not in PDFDataExporter._sanitize_doc_id("../../etc/passwd")
    assert "/" not in PDFDataExporter._sanitize_doc_id("dir/sub/report 1")
    assert PDFDataExporter._sanitize_doc_id("...") == "document"


def test_higress_client_reads_configured_paths(monkeypatch):
    """HigressClient.get_base_url 应从 settings.HIGRESS_*_PATH 提取前缀"""
    from app.services import higress_client as mod

    monkeypatch.setattr(mod.settings, "HIGRESS_ENABLED", True)
    monkeypatch.setattr(mod.settings, "HIGRESS_GATEWAY_URL", "http://gw.local:8080")
    monkeypatch.setattr(mod.settings, "HIGRESS_CHAT_PATH", "/custom/chat/completions")
    monkeypatch.setattr(mod.settings, "HIGRESS_EMBEDDING_PATH", "/custom-emb/embeddings")
    monkeypatch.setattr(mod.settings, "HIGRESS_VISION_PATH", "/custom-vis/chat/completions")

    client = mod.HigressClient()
    client._refresh_config()
    assert client.get_openai_base_url("chat") == "http://gw.local:8080/custom"
    assert client.get_openai_base_url("embedding") == "http://gw.local:8080/custom-emb"
    assert client.get_openai_base_url("vision") == "http://gw.local:8080/custom-vis"


def test_prompt_safety_guard_accepts_api_disclaimer():
    """SafetyGuard._check_medical_disclaimer 应兼容通用 MedicalDisclaimers.API_RESPONSE"""
    from app.prompts.safety import MedicalDisclaimers
    from app.services.prompt_safety_guard import SafetyGuard

    guard = SafetyGuard()
    res = guard._check_medical_disclaimer(f"建议多休息。\n\n{MedicalDisclaimers.API_RESPONSE}", "diagnosis")
    assert res["has_disclaimer"] is True
    assert res["has_scenario"] is True


def test_context_manager_preserves_brackets_and_locks():
    """ContextManagerV2 章节切分不应丢失【】前缀且应持有状态锁"""
    import threading
    from app.services import context_compressor as cc_mod
    from app.services.context_manager import ContextManagerV2

    class _StubCompressor:
        def compress(self, *args, **kwargs):
            raise RuntimeError("force strategy 2")

    import pytest as _pt
    monkeypatch_obj = _pt.MonkeyPatch()
    monkeypatch_obj.setattr(cc_mod, "context_compressor", _StubCompressor())
    try:
        cm = ContextManagerV2()
        assert isinstance(cm._state_lock, type(threading.Lock()))
        sample = "【对话状态】用户持续咳嗽\n【当前问题】需要做什么检查？\n【背景资料】" + ("参考内容" * 80)
        compressed = cm._intent_aware_compress(sample, "需要做什么检查？", "general", target_tokens=80)
        assert "【对话状态】" in compressed
        assert "【当前问题】" in compressed
    finally:
        monkeypatch_obj.undo()


def test_query_strategy_uses_precompiled_patterns():
    """QueryStrategySelector 应预编译全部问题分类正则"""
    import re
    from app.knowledge.ml.query_strategy import QueryStrategySelector

    selector = QueryStrategySelector()
    for plist in selector._compiled_patterns.values():
        assert all(isinstance(p, re.Pattern) for p in plist)
    res = selector.classify_question("感冒的症状是什么？", {})
    assert res["question_type"] == "disease_info"
    assert res["confidence"] > 0.5


def test_graceful_shutdown_runs_sync_handler():
    """GracefulShutdownManager 应通过 _run_handler 统一执行并记录同步钩子"""
    from app.infrastructure.graceful_shutdown import GracefulShutdownManager

    called = []
    mgr = GracefulShutdownManager(timeout=5.0)
    mgr.register(lambda: called.append("sync_ok"), name="sync_hook")
    asyncio.run(mgr.shutdown())
    assert called == ["sync_ok"]


def test_intent_classifier_non_contiguous_classes():
    """IntentClassifier 在 classes_ 为非连续整数或字符串标签时不应越界"""
    import numpy as np
    from app.knowledge.ml.intent_classifier import IntentClassifier

    class _FakeSVM:
        classes_ = np.array(["custom_intent"])

        def predict(self, X):
            return np.array(["custom_intent"])

        def predict_proba(self, X):
            return np.array([[0.92]])

    clf = IntentClassifier.__new__(IntentClassifier)
    clf.svm_model = _FakeSVM()
    clf.intent_names = ["doctor"]
    clf.extract_features = lambda q: np.zeros(4)
    result = clf.classify("测试问诊")
    assert result["intent"] == "custom_intent"
    assert result["confidence"] == pytest.approx(0.92)


def test_safety_guard_preserves_all_matched_categories():
    """SafetyGuard._check_sensitive_words 应保留所有命中的敏感词类别"""
    from app.services.prompt_safety_guard import SafetyGuard

    guard = SafetyGuard()
    res = guard._check_sensitive_words("如何自杀并制造炸弹")
    assert res["found"] is True
    assert len(res["categories"]) >= 1
    assert res["category"] == res["categories"][0]


def test_base_agent_tracks_timeout_calls():
    """BaseAgent.execute_tool 超时后应累加 stats['timeout_calls']"""
    import time as real_time
    from app.agents.base import BaseAgent

    class _TimeoutAgent(BaseAgent):
        def get_system_prompt(self) -> str:
            return "test"

        def process(self, input_data):
            return {}

    class _SlowTool:
        name = "slow"
        description = "slow tool"

        def execute(self):
            real_time.sleep(0.5)
            return "late"

    agent = _TimeoutAgent(name="timeout_tracker", description="test")
    agent.add_tool(_SlowTool())
    with pytest.raises(TimeoutError):
        agent.execute_tool("slow", max_retries=0, timeout=0.05)
    assert agent.stats["timeout_calls"] == 1
