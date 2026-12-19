"""异常类测试"""
import pytest
from app.common.exceptions import (
    BaseAppException,
    BusinessException,
    ValidationException,
    NotFoundException,
    UnauthorizedException,
    ErrorCode
)


def test_base_exception():
    """测试基础异常类"""
    exc = BaseAppException("测试错误", error_code="TEST001")
    assert str(exc) == "[TEST001] 测试错误"
    assert exc.error_code == "TEST001"
    assert exc.details == {}


def test_business_exception():
    """测试业务异常"""
    exc = BusinessException("业务错误", details={"field": "value"})
    assert exc.message == "业务错误"
    assert exc.details == {"field": "value"}


def test_validation_exception():
    """测试验证异常"""
    exc = ValidationException("验证失败")
    assert exc.message == "验证失败"


def test_not_found_exception():
    """测试未找到异常"""
    exc = NotFoundException("资源不存在")
    assert exc.message == "资源不存在"


def test_unauthorized_exception():
    """测试未授权异常"""
    exc = UnauthorizedException("未授权")
    assert exc.message == "未授权"


def test_exception_to_dict_uses_request_id():
    """BaseAppException.to_dict 应复用 tracing 中的 request_id 而非随机生成"""
    from app.common.tracing import TraceContext

    with TraceContext("req-test-123"):
        exc = BusinessException("业务错误", error_code=ErrorCode.INVALID_REQUEST)
        payload = exc.to_dict()
        assert payload["error"]["request_id"] == "req-test-123"


def test_circuit_breaker_half_open_single_probe(monkeypatch):
    """断路器从 OPEN 进入 HALF_OPEN 时只应放行 half_open_max_calls 个探测请求"""
    import time
    from app.infrastructure.retry import CircuitBreaker, CircuitState, CircuitOpenException
    from app.common.exceptions import BaseAppException

    cb = CircuitBreaker(name="test_cb", failure_threshold=1, recovery_timeout=0, half_open_max_calls=1)
    cb._state = CircuitState.OPEN
    cb._last_failure_time = time.time() - 5

    assert cb._should_allow_request() is True
    assert cb._state == CircuitState.HALF_OPEN
    assert cb._should_allow_request() is False
    assert issubclass(CircuitOpenException, BaseAppException)


def test_probe_llm_supports_higress(monkeypatch):
    """HIGRESS_ENABLED=True 时，即使 SILICONFLOW_API_KEY 为空 LLM 探针也应健康"""
    from app.infrastructure import health_probes
    from app.config import get_settings

    settings = get_settings()
    monkeypatch.setattr(settings, "HIGRESS_ENABLED", True)
    monkeypatch.setattr(settings, "SILICONFLOW_API_KEY", "")
    result = health_probes.probe_llm_sync()
    assert result["status"] == "healthy"
    assert result["provider"] == "higress"

