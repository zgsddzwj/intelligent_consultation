"""安全工具函数 - 极致优化版（防重放攻击、审计日志、数据加密、请求签名、Token刷新）"""
import re
import json
import hmac
import hashlib
import secrets
import time
import threading
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any, Tuple, Set
from jose import JWTError, jwt
from passlib.context import CryptContext
from app.config import get_settings
from app.utils.logger import app_logger

settings = get_settings()
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


# ========== 密码安全 ==========

# 密码强度检查正则（预编译）
_UPPERCASE_PATTERN = re.compile(r'[A-Z]')
_LOWERCASE_PATTERN = re.compile(r'[a-z]')
_DIGIT_PATTERN = re.compile(r'\d')
_SPECIAL_CHAR_PATTERN = re.compile(r'[!@#$%^&*(),.?":{}|<>_\-=+\[\]\\/]')


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password: str) -> str:
    return pwd_context.hash(password)


def check_password_strength(password: str) -> Tuple[bool, str, Dict[str, Any]]:
    score = 0
    max_score = 5
    checks = {
        "length": len(password) >= 8,
        "uppercase": bool(_UPPERCASE_PATTERN.search(password)),
        "lowercase": bool(_LOWERCASE_PATTERN.search(password)),
        "digit": bool(_DIGIT_PATTERN.search(password)),
        "special": bool(_SPECIAL_CHAR_PATTERN.search(password))
    }

    score = sum(checks.values())

    if score < 3:
        return False, "密码强度不足，请包含大小写字母、数字和特殊字符", {
            "score": score, "max_score": max_score, "checks": checks
        }
    elif score < 4:
        return True, "密码强度一般", {"score": score, "max_score": max_score, "checks": checks}
    else:
        return True, "密码强度优秀", {"score": score, "max_score": max_score, "checks": checks}


# ========== JWT令牌管理 ==========

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)

    to_encode.update({
        "exp": expire,
        "type": "access",
        "iat": datetime.now(timezone.utc),
        "jti": secrets.token_urlsafe(16)  # 唯一令牌ID
    })
    encoded_jwt = jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    return encoded_jwt


def create_refresh_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)

    to_encode.update({
        "exp": expire,
        "type": "refresh",
        "iat": datetime.now(timezone.utc),
        "jti": secrets.token_urlsafe(16)
    })
    encoded_jwt = jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
    return encoded_jwt


def decode_token(token: str) -> Optional[Dict[str, Any]]:
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        return payload
    except JWTError:
        return None


def decode_access_token(token: str) -> Optional[Dict[str, Any]]:
    """解码访问令牌（仅接受 access 类型）"""
    payload = decode_token(token)
    if payload and payload.get("type") == "access":
        return payload
    return None


def decode_refresh_token(token: str) -> Optional[Dict[str, Any]]:
    """解码刷新令牌（仅接受 refresh 类型）"""
    payload = decode_token(token)
    if payload and payload.get("type") == "refresh":
        return payload
    return None


def refresh_access_token(refresh_token: str) -> Optional[Tuple[str, str]]:
    """使用刷新令牌获取新的访问令牌和刷新令牌对
    
    Returns:
        (new_access_token, new_refresh_token) 或 None（如果刷新令牌无效）
    """
    payload = decode_refresh_token(refresh_token)
    if not payload:
        return None
    
    # 提取用户信息
    user_id = payload.get("sub")
    role = payload.get("role")
    username = payload.get("username")
    
    if not user_id:
        return None
    
    # 生成新的令牌对
    token_data = {
        "sub": user_id,
        "role": role,
        "username": username,
    }
    
    new_access = create_access_token(token_data)
    new_refresh = create_refresh_token(token_data)
    
    app_logger.info(f"Token已刷新: user_id={user_id}")
    return new_access, new_refresh


# 医疗咨询免责声明（统一委托至 prompts.safety.MedicalDisclaimers 单一来源）
from app.prompts.safety import MedicalDisclaimers

DISCLAIMER = MedicalDisclaimers.API_RESPONSE


# ========== 防重放攻击 ==========

class ReplayProtection:
    """请求重放保护器"""

    def __init__(self, window_seconds: int = 300):
        self._nonces: Set[str] = set()
        self._timestamps: Dict[str, float] = {}
        self._window = window_seconds
        self._lock = threading.Lock()

    def is_valid(self, nonce: str, timestamp: float) -> bool:
        """验证nonce是否有效"""
        with self._lock:
            now = time.time()

            # 时间戳检查（5分钟窗口）
            if abs(now - timestamp) > self._window:
                return False

            # nonce唯一性检查
            if nonce in self._nonces:
                return False

            self._nonces.add(nonce)
            self._timestamps[nonce] = now

            # 清理过期nonce
            self._cleanup(now)

            return True

    def _cleanup(self, now: float):
        """清理过期nonce"""
        expired = [n for n, ts in self._timestamps.items() if now - ts > self._window]
        for n in expired:
            self._nonces.discard(n)
            del self._timestamps[n]

    def generate_nonce(self) -> str:
        """生成唯一nonce"""
        return secrets.token_urlsafe(32)


replay_protection = ReplayProtection()


def verify_request_signature(
    method: str,
    path: str,
    body: str,
    timestamp: str,
    nonce: str,
    signature: str,
    secret: str
) -> bool:
    """验证请求签名（防篡改）"""
    try:
        # 时间戳检查
        ts = int(timestamp)
        if abs(time.time() - ts) > 300:
            return False

        # 先验证签名，再记录 nonce（防止未认证请求污染防重放存储）
        message = f"{method}:{path}:{body}:{timestamp}:{nonce}"
        expected = hmac.new(
            secret.encode(),
            message.encode(),
            hashlib.sha256
        ).hexdigest()

        if not hmac.compare_digest(expected, signature):
            return False

        return replay_protection.is_valid(nonce, ts)
    except Exception as e:
        app_logger.warning(f"签名验证失败: {e}")
        return False


# ========== 审计日志 ==========

class AuditLogger:
    """审计日志记录器"""

    SENSITIVE_FIELDS = {"password", "token", "secret", "api_key", "credit_card", "id_card"}

    @classmethod
    def log_access(
        cls,
        user_id: Optional[str],
        action: str,
        resource: str,
        result: str = "success",
        details: Optional[Dict] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None
    ):
        """记录访问审计日志"""
        # 脱敏处理
        safe_details = cls._sanitize(details) if details else None

        log_entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "user_id": user_id,
            "action": action,
            "resource": resource,
            "result": result,
            "details": safe_details,
            "ip_address": ip_address,
            "user_agent": user_agent,
        }

        app_logger.info(f"AUDIT: {json.dumps(log_entry, ensure_ascii=False, default=str)}")

    @classmethod
    def log_security_event(
        cls,
        event_type: str,
        severity: str,
        description: str,
        user_id: Optional[str] = None,
        ip_address: Optional[str] = None
    ):
        """记录安全事件"""
        log_entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "event_type": event_type,
            "severity": severity,
            "description": description,
            "user_id": user_id,
            "ip_address": ip_address,
        }

        if severity in ["high", "critical"]:
            app_logger.error(f"SECURITY: {json.dumps(log_entry, ensure_ascii=False, default=str)}")
        else:
            app_logger.warning(f"SECURITY: {json.dumps(log_entry, ensure_ascii=False, default=str)}")

    @classmethod
    def _sanitize(cls, data: Dict) -> Dict:
        """脱敏处理"""
        if not isinstance(data, dict):
            return data

        sanitized = {}
        for key, value in data.items():
            if any(sensitive in key.lower() for sensitive in cls.SENSITIVE_FIELDS):
                sanitized[key] = "***REDACTED***"
            elif isinstance(value, dict):
                sanitized[key] = cls._sanitize(value)
            else:
                sanitized[key] = value
        return sanitized


# ========== 数据加密 ==========

class DataEncryption:
    """数据加密工具"""

    @staticmethod
    def encrypt_field(value: str, key: Optional[str] = None) -> str:
        """简单字段加密（基于HMAC）"""
        if not value:
            return value
        secret = key or settings.SECRET_KEY
        return hmac.new(
            secret.encode(),
            value.encode(),
            hashlib.sha256
        ).hexdigest()[:16]

    @staticmethod
    def hash_sensitive(value: str) -> str:
        """敏感数据哈希（不可逆）"""
        if not value:
            return value
        salt = secrets.token_hex(8)
        hashed = hashlib.sha256(f"{value}{salt}".encode()).hexdigest()
        return f"{salt}${hashed}"

    @staticmethod
    def verify_hashed(value: str, hashed: str) -> bool:
        """验证哈希值"""
        if not hashed or "$" not in hashed:
            return False
        salt, hash_value = hashed.split("$", 1)
        expected = hashlib.sha256(f"{value}{salt}".encode()).hexdigest()
        return hmac.compare_digest(expected, hash_value)


# ========== 输入净化 ==========

# 危险子串（模块级常量，避免每次调用重建列表）
_DANGEROUS_SUBSTRINGS = (
    "<script", "</script>", "javascript:", "onerror=", "onload=",
    "eval(", "expression(", "<iframe", "</iframe>", "<object",
    "</object>", "<embed", "<link", "<meta", "vbscript:",
    "data:text/html", "<base", "<form", "</form>",
    "<input", "<textarea", "document.cookie", "window.location",
    "<svg/onload", "<img/onerror", "<body/onload",
)

# 输入净化正则（预编译，大小写不敏感，防止 <SCRIPT> 等大写绕过）
_DANGEROUS_SUBSTRING_PATTERN = re.compile(
    "|".join(re.escape(p) for p in _DANGEROUS_SUBSTRINGS),
    re.IGNORECASE,
)
_EVENT_ATTR_PATTERN = re.compile(r'\son\w+\s*=', re.IGNORECASE)
_DANGEROUS_TAG_PATTERN = re.compile(
    r'<(script|iframe|object|embed|form|input|textarea|link|meta|base)[^>]*>',
    re.IGNORECASE
)


def sanitize_input(text: str, max_length: int = 10000) -> str:
    """净化用户输入（增强XSS防护，大小写不敏感）"""
    if not text:
        return text

    # 长度限制
    text = text[:max_length]

    # 大小写不敏感移除危险子串
    text = _DANGEROUS_SUBSTRING_PATTERN.sub("", text)

    # 移除 HTML 事件属性（on*=）
    text = _EVENT_ATTR_PATTERN.sub('', text)

    # 移除嵌套的 HTML 标签
    text = _DANGEROUS_TAG_PATTERN.sub('', text)

    return text.strip()


def validate_ip_address(ip: str) -> bool:
    """验证IP地址格式"""
    import ipaddress
    try:
        ipaddress.ip_address(ip)
        return True
    except ValueError:
        return False
