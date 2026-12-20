"""LLM 结构化输出解析与多模态图像编码共享工具"""
import base64
import json
import re
from typing import Any, Optional

_FENCED_JSON_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)
_JSON_DECODER = json.JSONDecoder()


def extract_json_from_llm(text: str) -> Optional[Any]:
    """从 LLM 文本响应中稳健提取 JSON 对象/数组（支持代码块与任意嵌套结构）。

    策略顺序：
    1. 直接 json.loads
    2. Markdown fenced code block (```json ... ```)
    3. 基于 json.JSONDecoder.raw_decode 的嵌套对象/数组扫描
    """
    if not text:
        return None
    stripped = text.strip()

    try:
        return json.loads(stripped)
    except (json.JSONDecodeError, TypeError):
        pass

    for match in _FENCED_JSON_RE.finditer(stripped):
        candidate = match.group(1).strip()
        if not candidate:
            continue
        try:
            return json.loads(candidate)
        except (json.JSONDecodeError, TypeError):
            continue

    for idx, ch in enumerate(stripped):
        if ch not in ("{", "["):
            continue
        try:
            obj, _end = _JSON_DECODER.raw_decode(stripped, idx)
            return obj
        except json.JSONDecodeError:
            continue

    return None


def detect_image_mime(data: bytes, fallback: str = "image/jpeg") -> str:
    """根据文件魔数探测真实图片 MIME 类型（防御错误的后缀或 Content-Type）。"""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith(b"BM"):
        return "image/bmp"
    return fallback if fallback.startswith("image/") else "image/jpeg"


def encode_image_data_uri(data: bytes, content_type: str = "") -> str:
    """将图片字节编码为带准确 MIME 类型的 data URI。"""
    mime = detect_image_mime(data, fallback=content_type or "image/jpeg")
    b64 = base64.b64encode(data).decode("ascii")
    return f"data:{mime};base64,{b64}"
