"""事务管理测试"""
import pytest
from app.common.transaction import transaction_context
from app.common.exceptions import DatabaseException
from sqlalchemy.exc import SQLAlchemyError


def test_transaction_context_success(db_session):
    """测试事务上下文成功提交"""
    with transaction_context(db_session) as db:
        # 模拟数据库操作
        assert db is not None


def test_transaction_context_rollback(db_session):
    """测试事务上下文回滚且不泄露底层SQL错误细节"""
    with pytest.raises(DatabaseException) as exc_info:
        with transaction_context(db_session) as db:
            # 模拟数据库错误
            raise SQLAlchemyError("SELECT secret_table FROM internal_db")
    assert "secret_table" not in exc_info.value.message


def test_resolve_db_from_service_attribute(db_session):
    """_resolve_db 应从 args[0].db 提取会话对象而非返回 args[0] 本身"""
    from types import SimpleNamespace
    from app.common.transaction import _resolve_db

    svc = SimpleNamespace(db=db_session)
    resolved, should_close = _resolve_db("db", (svc,), {})
    assert resolved is db_session
    assert should_close is False

