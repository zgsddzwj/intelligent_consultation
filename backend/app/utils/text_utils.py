"""中文医疗文本分词与词元工具（替代无效的空格 str.split()）"""
import re
from typing import FrozenSet, List, Set

CHINESE_STOPWORDS: FrozenSet[str] = frozenset({
    "的", "了", "在", "是", "我", "有", "和", "就", "不", "人", "都", "一", "一个",
    "上", "也", "很", "到", "说", "要", "去", "你", "会", "着", "没有", "看", "好",
    "自己", "这", "吗", "呢", "啊", "吧", "请问", "可以",
})

_FALLBACK_TOKEN_RE = re.compile(r"[\u4e00-\u9fff]+|[a-zA-Z0-9]+")


def tokenize_chinese(text: str, *, min_len: int = 2, remove_stopwords: bool = True) -> List[str]:
    """中文优先分词（使用 jieba；不可用时退回 CJK+英文数字正则切分）。"""
    if not text:
        return []
    lowered = text.lower()
    try:
        import jieba
        raw_tokens = jieba.cut(lowered)
    except ImportError:
        raw_tokens = _FALLBACK_TOKEN_RE.findall(lowered)

    tokens: List[str] = []
    for tok in raw_tokens:
        t = tok.strip()
        if len(t) < min_len:
            continue
        if remove_stopwords and t in CHINESE_STOPWORDS:
            continue
        tokens.append(t)
    return tokens


def token_set(text: str, *, min_len: int = 2) -> Set[str]:
    """返回去重后的中文词元集合。"""
    return set(tokenize_chinese(text, min_len=min_len))
