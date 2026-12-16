"""数据验证器 - 增强版（环境校验、输入验证增强、医疗专用验证）"""
import re
from typing import List, Dict, Any, Tuple


class RiskKeywords:
    """风险关键词（扩展版）"""
    HIGH_RISK_KEYWORDS = [
        "胸痛", "呼吸困难", "意识不清", "大出血", "剧烈疼痛",
        "休克", "昏迷", "抽搐", "急性", "紧急", "心梗", "脑出血",
        "心脏骤停", "窒息", "中毒", "溺水", "触电", "烧伤", "骨折"
    ]
    
    MEDIUM_RISK_KEYWORDS = [
        "持续发热", "持续疼痛", "反复", "加重", "恶化",
        "头晕", "恶心", "呕吐", "腹泻", "皮疹", "肿胀"
    ]
    
    LOW_RISK_KEYWORDS = [
        "轻微", "偶尔", "轻微不适", "咨询", "了解"
    ]


def detect_high_risk_content(text: str) -> Dict[str, Any]:
    """检测高风险内容（增强版，支持风险评分）"""
    text_lower = text.lower()
    
    high_risk_found = []
    medium_risk_found = []
    low_risk_found = []
    
    for keyword in RiskKeywords.HIGH_RISK_KEYWORDS:
        if keyword in text_lower:
            high_risk_found.append(keyword)
    
    for keyword in RiskKeywords.MEDIUM_RISK_KEYWORDS:
        if keyword in text_lower:
            medium_risk_found.append(keyword)
    
    for keyword in RiskKeywords.LOW_RISK_KEYWORDS:
        if keyword in text_lower:
            low_risk_found.append(keyword)
    
    # 计算风险评分
    risk_score = len(high_risk_found) * 3 + len(medium_risk_found) * 1 - len(low_risk_found) * 0.5
    
    if high_risk_found:
        risk_level = "high"
    elif risk_score >= 2:
        risk_level = "medium"
    else:
        risk_level = "low"
    
    return {
        "risk_level": risk_level,
        "risk_score": risk_score,
        "high_risk_keywords": high_risk_found,
        "medium_risk_keywords": medium_risk_found,
        "low_risk_keywords": low_risk_found,
        "requires_immediate_attention": risk_level == "high"
    }


# XSS防护模式（模块加载时预编译，输入清理为每请求热路径）
_XSS_COMPILED_PATTERNS = [
    (re.compile(r'<script[^>]*>.*?</script>', re.IGNORECASE | re.DOTALL), ''),
    (re.compile(r'javascript:', re.IGNORECASE), ''),
    (re.compile(r'on\w+\s*=', re.IGNORECASE), ''),
    (re.compile(r'<iframe[^>]*>.*?</iframe>', re.IGNORECASE | re.DOTALL), ''),
    (re.compile(r'<object[^>]*>.*?</object>', re.IGNORECASE | re.DOTALL), ''),
    (re.compile(r'<embed[^>]*>', re.IGNORECASE), ''),
    (re.compile(r'data:text/html', re.IGNORECASE), ''),
    (re.compile(r'vbscript:', re.IGNORECASE), ''),
    (re.compile(r'<link[^>]*>', re.IGNORECASE), ''),
    (re.compile(r'<meta[^>]*>', re.IGNORECASE), ''),
]

# 输入校验与医疗专用格式正则（预编译）
_VALID_CHARS_PATTERN = re.compile(r'[一-鿿a-zA-Z0-9]')
_MRN_PATTERN = re.compile(r'^[A-Za-z0-9\-]+$')
_PHONE_PATTERN = re.compile(r'^1[3-9]\d{9}$')
_ID_CARD_PATTERN = re.compile(r'(\d{15})|(\d{17}[\dXx])')


def sanitize_user_input(text: str, max_length: int = 5000) -> str:
    """清理用户输入（增强XSS防护）"""
    if not text:
        return ""

    for pattern, replacement in _XSS_COMPILED_PATTERNS:
        text = pattern.sub(replacement, text)
    
    # 限制长度
    if len(text) > max_length:
        text = text[:max_length]
    
    return text.strip()


def validate_consultation_input(data: Dict[str, Any]) -> Tuple[bool, str]:
    """验证咨询输入（增强版）"""
    if not data or not isinstance(data, dict):
        return False, "请求数据无效"
    
    message = data.get("message")
    if not message:
        return False, "消息内容不能为空"
    
    if not isinstance(message, str):
        return False, "消息内容必须是字符串"
    
    message = message.strip()
    
    if len(message) < 2:
        return False, "消息内容太短，请至少输入2个字符"
    
    if len(message) > 5000:
        return False, "消息内容太长，请控制在5000字符以内"
    
    # 检查是否全为特殊字符
    if not _VALID_CHARS_PATTERN.search(message):
        return False, "消息内容应包含有效的文字或数字"
    
    return True, ""


# 允许的图片MIME类型
ALLOWED_IMAGE_TYPES = {
    'image/jpeg',
    'image/png',
    'image/gif',
    'image/webp',
    'image/bmp',
}


def validate_image_file(content_type: str, file_size: int, max_size: int = 10 * 1024 * 1024) -> Tuple[bool, str]:
    """验证图片文件"""
    if not content_type:
        return False, "无法识别文件类型"
    
    if content_type not in ALLOWED_IMAGE_TYPES:
        return False, f"不支持的文件类型: {content_type}，仅支持 JPG/PNG/GIF/WebP/BMP"
    
    if file_size > max_size:
        return False, f"文件大小超过限制，最大允许 {max_size / 1024 / 1024:.0f}MB"
    
    if file_size == 0:
        return False, "文件不能为空"
    
    return True, ""


# ========== 环境校验 ==========

def validate_environment() -> Tuple[bool, List[str], List[str]]:
    """验证运行环境配置是否完整

    Returns:
        (is_valid, errors, warnings)：errors 为阻断性错误，warnings 仅为可选功能缺失提示，
        两者分离以避免生产 fail-fast 把可降级项误判为启动阻断。
    """
    from app.config import get_settings
    settings = get_settings()

    errors = []
    warnings = []

    # 测试环境跳过严格校验（CI/单元测试使用）
    if settings.ENVIRONMENT in ("testing", "test"):
        return True, errors, warnings

    # 必需配置
    if not settings.DATABASE_URL:
        errors.append("DATABASE_URL: 数据库连接URL未配置")

    if not settings.SECRET_KEY:
        errors.append("SECRET_KEY: JWT密钥未配置")
    
    # LLM配置检查
    if settings.LLM_PROVIDER == "siliconflow" and not settings.SILICONFLOW_API_KEY:
        errors.append("SILICONFLOW_API_KEY: 使用硅基流动但未配置API Key")
    
    # 可选配置警告
    if not settings.REDIS_URL:
        warnings.append("REDIS_URL: Redis未配置，缓存功能将不可用")
    
    if not settings.NEO4J_PASSWORD:
        warnings.append("NEO4J_PASSWORD: Neo4j密码未配置，知识图谱功能可能不可用")
    
    if not settings.LANGFUSE_PUBLIC_KEY or not settings.LANGFUSE_SECRET_KEY:
        warnings.append("Langfuse密钥未配置，可观测性功能将不可用")
    
    return len(errors) == 0, errors, warnings


# ========== 医疗专用验证 ==========

def validate_medical_record_number(mrn: str) -> bool:
    """验证病历号格式"""
    if not mrn:
        return False
    # 支持数字、字母、连字符
    return bool(_MRN_PATTERN.match(mrn))


def validate_phone_number(phone: str) -> Tuple[bool, str]:
    """验证手机号格式"""
    if not phone:
        return False, "手机号不能为空"

    if _PHONE_PATTERN.match(phone):
        return True, ""
    
    return False, "手机号格式不正确"


def validate_id_card(id_card: str) -> Tuple[bool, str]:
    """验证身份证号格式（简单校验）"""
    if not id_card:
        return False, "身份证号不能为空"
    
    # 15位或18位
    if not _ID_CARD_PATTERN.match(id_card):
        return False, "身份证号格式不正确"
    
    return True, ""


# ========== 医疗实体关键词扩展 ==========

# 常见药品名（通用名 + 常见商品名）
DRUG_KEYWORDS = [
    "阿莫西林", "头孢", "青霉素", "阿奇霉素", "布洛芬", "对乙酰氨基酚",
    "感冒灵", "板蓝根", "连花清瘟", "藿香正气", "云南白药",
    "硝苯地平", "氨氯地平", "二甲双胍", "胰岛素", "阿司匹林",
    "奥美拉唑", "雷尼替丁", "蒙脱石散", "双歧杆菌",
    "氯雷他定", "西替利嗪", "红霉素", "甲硝唑", "左氧氟沙星",
]

# 常见身体部位
BODY_PART_KEYWORDS = [
    "头", "胸", "腹", "背", "腰", "颈", "肩", "手", "脚", "腿",
    "眼", "耳", "鼻", "喉", "口", "牙", "胃", "肝", "肾", "肺",
    "心", "关节", "皮肤",
]

# 剂量模式：数字 + 单位
_DOSAGE_PATTERN = re.compile(
    r'(\d+(?:\.\d+)?)\s*'
    r'(mg|g|ml|l|片|粒|袋|支|滴|次|颗|丸|喷|微克|μg|mcg|iu|u)'
    r'(?:\s*/\s*(?:次|天|日|kg|小时|h))?'
    r'',
    re.IGNORECASE
)


def extract_medical_entities(text: str) -> Dict[str, Any]:
    """提取文本中的医疗实体（增强版：含药品、剂量、身体部位）"""
    entities: Dict[str, Any] = {
        "symptoms": [],
        "diseases": [],
        "drugs": [],
        "body_parts": [],
        "dosages": [],
    }

    # 常见症状关键词
    symptom_keywords = ["疼痛", "发热", "咳嗽", "头晕", "恶心", "呕吐", "腹泻", "皮疹"]
    for kw in symptom_keywords:
        if kw in text:
            entities["symptoms"].append(kw)

    # 常见疾病关键词
    disease_keywords = ["感冒", "流感", "高血压", "糖尿病", "心脏病", "肺炎"]
    for kw in disease_keywords:
        if kw in text:
            entities["diseases"].append(kw)

    # 药品名提取
    for kw in DRUG_KEYWORDS:
        if kw in text:
            entities["drugs"].append(kw)

    # 身体部位提取
    for kw in BODY_PART_KEYWORDS:
        if kw in text:
            entities["body_parts"].append(kw)

    # 剂量识别
    for match in _DOSAGE_PATTERN.finditer(text):
        entities["dosages"].append(match.group(0).strip())

    return entities
