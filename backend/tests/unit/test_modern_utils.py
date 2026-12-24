"""现代化重构工具与架构原语回归测试"""
import threading
import pytest


def test_thread_safe_singleton_concurrency_and_reset():
    """ThreadSafeSingleton 在多线程并发下应只构造一次实例，reset 后重新构造"""
    from app.common.singleton import ThreadSafeSingleton

    calls = 0
    lock = threading.Lock()

    def _factory():
        nonlocal calls
        with lock:
            calls += 1
        return object()

    holder = ThreadSafeSingleton(_factory)
    results = []
    threads = [threading.Thread(target=lambda: results.append(holder.get())) for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert calls == 1
    assert len({id(r) for r in results}) == 1

    first = results[0]
    holder.reset()
    second = holder.get()
    assert calls == 2
    assert second is not first


def test_sqlalchemy_utcnow_is_timezone_aware():
    """database.base.utcnow() 应返回时区感知的 UTC datetime"""
    from datetime import timezone
    from app.database.base import utcnow

    now = utcnow()
    assert now.tzinfo is timezone.utc


def test_graph_accumulator_deduplicates_nodes_and_edges():
    """GraphAccumulator 应去重节点与关系并正确构建力导向图结构"""
    from app.knowledge.graph.visualization import build_graph_visualization

    records = [
        {
            "dept": {"name": "呼吸内科"},
            "s": {"name": "咳嗽"},
            "d": {"name": "肺炎"},
            "drug": {"name": "阿莫西林"},
            "exam": {"name": "胸片"},
        },
        {
            "dept": {"name": "呼吸内科"},
            "s": {"name": "咳嗽"},
            "d": {"name": "肺炎"},
            "drug": {"name": "阿莫西林"},
            "exam": None,
        },
    ]
    graph = build_graph_visualization(records)
    assert len(graph["nodes"]) == 5
    assert len(graph["links"]) == 4


def test_extract_json_from_llm_handles_nested_and_fenced():
    """extract_json_from_llm 应支持 Markdown 代码块与任意嵌套 JSON 对象"""
    from app.utils.llm_parsers import extract_json_from_llm

    fenced = '分析结果：\n```json\n{"diseases": ["肺炎"], "meta": {"conf": 0.9}}\n```\n完毕'
    assert extract_json_from_llm(fenced) == {"diseases": ["肺炎"], "meta": {"conf": 0.9}}

    nested = '前缀说明 {"a": {"b": [1, 2, {"c": "ok"}]}} 尾部'
    assert extract_json_from_llm(nested) == {"a": {"b": [1, 2, {"c": "ok"}]}}
    assert extract_json_from_llm("无 JSON 内容") is None


def test_detect_image_mime_magic_bytes():
    """detect_image_mime 应依据文件魔数准确识别图片 MIME"""
    from app.utils.llm_parsers import detect_image_mime, encode_image_data_uri

    assert detect_image_mime(b"\x89PNG\r\n\x1a\nrest") == "image/png"
    assert detect_image_mime(b"\xff\xd8\xff\xe0rest") == "image/jpeg"
    assert detect_image_mime(b"GIF89arest") == "image/gif"
    assert detect_image_mime(b"RIFF\x00\x00\x00\x00WEBPrest") == "image/webp"
    assert detect_image_mime(b"BMrest") == "image/bmp"

    uri = encode_image_data_uri(b"\x89PNG\r\n\x1a\n1234")
    assert uri.startswith("data:image/png;base64,")


def test_tokenize_chinese_works_without_spaces():
    """tokenize_chinese 应能切分无空格中文医疗文本并过滤停用词"""
    from app.utils.text_utils import tokenize_chinese, token_set

    tokens = tokenize_chinese("请问高血压患者可以吃阿司匹林吗？")
    assert len(tokens) >= 2
    assert "高血压" in tokens
    assert "阿司匹林" in tokens
    assert "请问" not in tokens
    assert "高血压" in token_set("高血压治疗方案")


def test_cors_origins_supports_comma_and_json():
    """Settings.CORS_ORIGINS 应同时支持逗号分隔字符串与 JSON 数组"""
    from app.config import Settings

    assert Settings(CORS_ORIGINS="https://a.com, https://b.com").CORS_ORIGINS == [
        "https://a.com",
        "https://b.com",
    ]
    assert Settings(CORS_ORIGINS='["https://c.com"]').CORS_ORIGINS == ["https://c.com"]


def test_retriever_deduplicate_avoids_prefix_collision():
    """Retriever._deduplicate_and_fuse 应基于全文 SHA-256 去重，共享前 100 字的不同文档不应合并"""
    from app.knowledge.rag.retriever import Retriever

    retriever = Retriever.__new__(Retriever)
    shared_prefix = "临床指南公共页眉：" + ("A" * 110)
    d1 = {"text": shared_prefix + " 高血压治疗方案", "score": 0.9}
    d2 = {"text": shared_prefix + " 糖尿病治疗方案", "score": 0.8}
    d3 = {"text": shared_prefix + " 高血压治疗方案", "score": 0.95}

    fused = retriever._deduplicate_and_fuse([d1, d2, d3], top_k=5)
    assert len(fused) == 2
    assert fused[0]["score"] == 0.95
    assert fused[0]["retrieval_count"] == 2
    assert "retrieval_count" not in d1
