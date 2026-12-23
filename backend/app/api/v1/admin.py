"""管理后台API — 用户管理/数据管理/安全设置/系统监控/导出报告"""
import time
import csv
import io
import json
from typing import Optional, List, Literal
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy import select, or_, text, func

from app.dependencies import get_db, require_admin
from app.models.user import User, UserRole
from app.models.consultation import Consultation, ConsultationStatus, AgentType
from app.models.knowledge import KnowledgeDocument
from app.config import get_settings
from app.utils.logger import app_logger
from app.common.exceptions import NotFoundException, ValidationException, ErrorCode
from app.common.transaction import transactional

# 全部管理端点要求管理员角色（JWT认证 + role=admin 校验）
router = APIRouter(dependencies=[Depends(require_admin)])
settings = get_settings()

# 应用启动时间
_STARTUP_TIME = time.time()

# 单次批量操作允许的最大用户数（防止超大请求拖垮事务）
MAX_BATCH_USER_IDS = 200

# 导出报告单表最大导出行数（避免全表加载导致内存溢出/超时）
MAX_EXPORT_ROWS = 10000


def _is_truthy_flag(value) -> bool:
    """统一解析数据库中以字符串/布尔存储的标记位（兼容 '1'/'true'/True）。"""
    if isinstance(value, bool):
        return value
    return str(value).lower() in ("1", "true")


def _escape_like(value: str) -> str:
    """转义 SQL LIKE/ILIKE 通配符（\\、%、_），防止用户输入通配符触发全表扫描或意外匹配。"""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _sanitize_csv_cell(value: object) -> str:
    """防护 CSV/Excel 公式注入：对危险前缀字符加单引号中和。"""
    text_val = str(value)
    if text_val and text_val[0] in _CSV_FORMULA_PREFIXES:
        return f"'{text_val}"
    return text_val


# ========== 请求/响应模型 ==========

class UserListResponse(BaseModel):
    """用户列表响应"""
    users: List[dict]
    total: int
    page: int
    page_size: int


class UserUpdateRequest(BaseModel):
    """用户更新请求"""
    role: Optional[str] = Field(None, description="角色: patient/doctor/admin")
    is_active: Optional[bool] = Field(None, description="是否启用")
    full_name: Optional[str] = Field(None, description="姓名")


class UserBatchActionRequest(BaseModel):
    """用户批量操作请求"""
    user_ids: List[int] = Field(
        ...,
        min_length=1,
        max_length=MAX_BATCH_USER_IDS,
        description=f"用户ID列表（单次最多 {MAX_BATCH_USER_IDS} 个）",
    )
    action: Literal["activate", "deactivate", "delete"] = Field(
        ..., description="操作: activate/deactivate/delete"
    )


class DataStatsResponse(BaseModel):
    """数据统计响应"""
    users: dict
    consultations: dict
    knowledge_documents: dict
    database: dict


class SecurityConfigResponse(BaseModel):
    """安全配置响应"""
    rbac: dict
    rate_limit: dict
    jwt: dict
    encryption: dict
    trusted_hosts: List[str]


class SystemMetricsResponse(BaseModel):
    """系统指标响应"""
    uptime_seconds: int
    version: str
    environment: str
    performance: dict
    alerts: dict
    components: dict


class ExportReportRequest(BaseModel):
    """导出报告请求"""
    format: Literal["json", "csv"] = Field("json", description="导出格式: json/csv")
    sections: List[Literal["users", "consultations", "knowledge", "system"]] = Field(
        default_factory=lambda: ["users", "consultations", "knowledge", "system"],
        min_length=1,
        description="导出内容模块",
    )


# ========== 用户管理 ==========

@router.get("/users", response_model=UserListResponse, summary="用户列表")
def get_users(
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    role: Optional[str] = Query(None, description="按角色筛选"),
    keyword: Optional[str] = Query(None, description="搜索用户名/邮箱"),
    db: Session = Depends(get_db),
):
    """获取用户列表（支持分页、筛选、搜索）"""
    stmt = select(User)

    if role:
        try:
            role_enum = UserRole(role)
            stmt = stmt.where(User.role == role_enum)
        except ValueError:
            raise ValidationException(
                f"无效的角色筛选值: {role}，可选值: {[r.value for r in UserRole]}",
                error_code=ErrorCode.VALIDATION_ERROR,
            )

    if keyword:
        cleaned_keyword = keyword.strip()
        if cleaned_keyword:
            like_pattern = f"%{_escape_like(cleaned_keyword)}%"
            stmt = stmt.where(
                or_(
                    User.username.ilike(like_pattern, escape="\\"),
                    User.email.ilike(like_pattern, escape="\\"),
                )
            )

    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    users = db.scalars(
        stmt.order_by(User.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    user_list = [
        {
            "id": u.id,
            "username": u.username,
            "email": u.email,
            "role": u.role.value if u.role else "patient",
            "full_name": u.full_name,
            "is_active": _is_truthy_flag(u.is_active),
            "created_at": u.created_at.isoformat() if u.created_at else None,
        }
        for u in users
    ]

    return UserListResponse(users=user_list, total=total, page=page, page_size=page_size)


@router.put("/users/{user_id}", summary="更新用户")
@transactional()
def update_user(
    user_id: int,
    update: UserUpdateRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_admin),
):
    """更新用户信息（角色/状态/姓名）"""
    if user_id == current_user.get("user_id"):
        if update.is_active is False:
            raise ValidationException(
                "不能禁用当前登录的管理员账号", error_code=ErrorCode.VALIDATION_ERROR
            )
        if update.role is not None and update.role != UserRole.ADMIN.value:
            raise ValidationException(
                "不能降级当前登录的管理员角色", error_code=ErrorCode.VALIDATION_ERROR
            )

    user = db.scalar(select(User).where(User.id == user_id))
    if not user:
        raise NotFoundException(f"用户 {user_id} 不存在", error_code=ErrorCode.DATA_NOT_FOUND)

    if update.role is not None:
        try:
            user.role = UserRole(update.role)
        except ValueError:
            raise ValidationException(f"无效的角色: {update.role}", error_code=ErrorCode.VALIDATION_ERROR)

    if update.is_active is not None:
        user.is_active = "1" if update.is_active else "0"

    if update.full_name is not None:
        user.full_name = update.full_name

    app_logger.info(f"管理员更新用户 {user_id}: role={update.role}, is_active={update.is_active}")
    return {"message": "用户更新成功", "user_id": user_id}


@router.delete("/users/{user_id}", summary="删除用户")
@transactional()
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_admin),
):
    """删除用户"""
    if user_id == current_user.get("user_id"):
        raise ValidationException(
            "不能删除当前登录的管理员账号", error_code=ErrorCode.VALIDATION_ERROR
        )

    user = db.scalar(select(User).where(User.id == user_id))
    if not user:
        raise NotFoundException(f"用户 {user_id} 不存在", error_code=ErrorCode.DATA_NOT_FOUND)

    db.delete(user)
    app_logger.info(f"管理员删除用户 {user_id}")
    return {"message": "用户删除成功", "user_id": user_id}


@router.post("/users/batch", summary="批量操作用户")
@transactional()
def batch_action_users(
    request: UserBatchActionRequest,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_admin),
):
    """批量启用/禁用/删除用户"""
    if (
        request.action in ("deactivate", "delete")
        and current_user.get("user_id") in request.user_ids
    ):
        raise ValidationException(
            "批量操作不能禁用或删除当前登录的管理员账号",
            error_code=ErrorCode.VALIDATION_ERROR,
        )

    # 一次性查出目标用户，避免逐个 id 查询造成 N+1
    users = db.scalars(select(User).where(User.id.in_(request.user_ids))).all()

    affected = 0
    for user in users:
        if request.action == "activate":
            user.is_active = "1"
            affected += 1
        elif request.action == "deactivate":
            user.is_active = "0"
            affected += 1
        elif request.action == "delete":
            db.delete(user)
            affected += 1

    app_logger.info(f"批量{request.action}用户: {affected} 条记录")
    return {"message": f"批量操作完成，影响 {affected} 条记录", "affected": affected}


# ========== 数据管理 ==========

@router.get("/data/stats", response_model=DataStatsResponse, summary="数据统计")
def get_data_stats(db: Session = Depends(get_db)):
    """获取各数据表的统计信息（聚合查询：旧实现逐角色/逐状态/逐Agent发N次COUNT）"""
    # 用户统计：单条GROUP BY
    user_rows = db.execute(
        select(
            User.is_active,
            User.role,
            func.count(User.id),
        ).group_by(User.is_active, User.role)
    ).all()
    total_users = sum(c for _, _, c in user_rows)
    active_users = sum(c for active, _, c in user_rows if _is_truthy_flag(active))
    doctor_count = sum(c for _, role, c in user_rows if role == UserRole.DOCTOR)
    admin_count = sum(c for _, role, c in user_rows if role == UserRole.ADMIN)

    # 咨询统计：单条GROUP BY同时得到总量/完成量/按Agent分布
    consultation_rows = db.execute(
        select(
            Consultation.status,
            Consultation.agent_type,
            func.count(Consultation.id),
        ).group_by(Consultation.status, Consultation.agent_type)
    ).all()
    total_consultations = sum(c for _, _, c in consultation_rows)
    completed_consultations = sum(
        c for status, _, c in consultation_rows if status == ConsultationStatus.COMPLETED
    )
    agent_stats = {agent_type.value: 0 for agent_type in AgentType}
    for _, agent_type, c in consultation_rows:
        if agent_type is not None:
            agent_stats[agent_type.value] += c

    # 知识文档统计：单条GROUP BY
    doc_rows = db.execute(
        select(
            KnowledgeDocument.is_indexed,
            func.count(KnowledgeDocument.id),
            func.sum(KnowledgeDocument.file_size),
        ).group_by(KnowledgeDocument.is_indexed)
    ).all()
    total_docs = sum(c for _, c, _ in doc_rows)
    indexed_docs = sum(c for idx, c, _ in doc_rows if _is_truthy_flag(idx))
    total_file_size = sum(sz or 0 for _, _, sz in doc_rows)

    # 数据库大小（PostgreSQL）
    db_size = 0
    try:
        result = db.execute(text("SELECT pg_database_size(current_database())")).scalar()
        db_size = result or 0
    except Exception as e:
        app_logger.warning(f"获取数据库大小失败: {e}")

    return DataStatsResponse(
        users={
            "total": total_users,
            "active": active_users,
            "doctors": doctor_count,
            "admins": admin_count,
        },
        consultations={
            "total": total_consultations,
            "completed": completed_consultations,
            "by_agent": agent_stats,
        },
        knowledge_documents={
            "total": total_docs,
            "indexed": indexed_docs,
            "unindexed": total_docs - indexed_docs,
            "total_file_size_bytes": total_file_size,
        },
        database={
            "size_bytes": db_size,
            "size_mb": round(db_size / 1024 / 1024, 2) if db_size else 0,
        },
    )


# ========== 安全设置 ==========

@router.get("/security/config", response_model=SecurityConfigResponse, summary="安全配置")
def get_security_config():
    """获取当前安全配置（脱敏展示）"""
    from app.common.rbac import ROLE_PERMISSIONS

    role_permissions = {}
    for role, perms in ROLE_PERMISSIONS.items():
        role_permissions[role.value] = [p.value for p in perms]

    return SecurityConfigResponse(
        rbac={
            "enabled": settings.ENABLE_RBAC,
            "roles": role_permissions,
        },
        rate_limit={
            "enabled": settings.RATE_LIMIT_ENABLED,
            "max_calls": settings.RATE_LIMIT_CALLS,
            "period_seconds": settings.RATE_LIMIT_PERIOD,
            "fail_closed": settings.RATE_LIMIT_FAIL_CLOSED,
        },
        jwt={
            "algorithm": settings.ALGORITHM,
            "access_token_expire_minutes": settings.ACCESS_TOKEN_EXPIRE_MINUTES,
            "refresh_token_expire_days": settings.REFRESH_TOKEN_EXPIRE_DAYS,
        },
        encryption={
            "enabled": settings.ENABLE_DATA_ENCRYPTION,
            "key_configured": bool(settings.ENCRYPTION_KEY),
        },
        trusted_hosts=settings.TRUSTED_HOSTS,
    )


# ========== 系统监控 ==========

@router.get("/system/metrics", response_model=SystemMetricsResponse, summary="系统指标")
def get_system_metrics(db: Session = Depends(get_db)):
    """获取系统运行指标"""
    from app.infrastructure.monitoring import performance_monitor

    # 性能摘要
    perf_summary = performance_monitor.get_metrics_summary()

    # 告警状态
    alerts = performance_monitor.get_alerting_metrics()

    # 组件状态（复用统一探针）
    from app.infrastructure.health_probes import (
        probe_llm_sync,
        probe_milvus_sync,
        probe_neo4j_sync,
        probe_redis_sync,
    )

    components = {}

    # PostgreSQL
    try:
        db.execute(text("SELECT 1"))
        components["database"] = {"status": "healthy"}
    except Exception as e:
        components["database"] = {"status": "unhealthy", "error": str(e)[:100]}

    # Redis
    try:
        redis_info = probe_redis_sync()
        components["redis"] = {
            "status": redis_info.get("status", "unknown"),
            "connected_clients": redis_info.get("connected_clients"),
        }
    except Exception as e:
        components["redis"] = {"status": "unhealthy", "error": str(e)[:100]}

    # Neo4j
    try:
        neo4j_health = probe_neo4j_sync()
        components["neo4j"] = {
            "status": neo4j_health.get("status", "unknown"),
            "connected": neo4j_health.get("connected", False),
        }
    except Exception as e:
        components["neo4j"] = {"status": "unhealthy", "error": str(e)[:100]}

    # Milvus
    try:
        milvus_health = probe_milvus_sync()
        components["milvus"] = {
            "status": milvus_health.get("status", "unknown"),
        }
    except Exception as e:
        components["milvus"] = {"status": "unhealthy", "error": str(e)[:100]}

    # LLM
    llm_info = probe_llm_sync()
    components["llm"] = llm_info

    return SystemMetricsResponse(
        uptime_seconds=int(time.time() - _STARTUP_TIME),
        version=settings.APP_VERSION,
        environment=settings.ENVIRONMENT,
        performance=perf_summary,
        alerts=alerts,
        components=components,
    )


# ========== 导出报告 ==========

@router.post("/export", summary="导出系统报告")
def export_report(
    request: ExportReportRequest,
    db: Session = Depends(get_db),
):
    """导出系统报告（支持 JSON / CSV 格式）"""
    # 单表最多导出 MAX_EXPORT_ROWS 行，超出部分截断并告警（避免全表加载导致内存溢出/超时）
    def _limited_rows(stmt, section: str):
        rows = db.execute(stmt.limit(MAX_EXPORT_ROWS + 1)).all()
        if len(rows) > MAX_EXPORT_ROWS:
            app_logger.warning(
                f"导出报告 {section} 数据超过上限 {MAX_EXPORT_ROWS} 行，已截断"
            )
            return rows[:MAX_EXPORT_ROWS]
        return rows

    now_utc = datetime.now(timezone.utc)
    report_data: dict = {}
    report_data["exported_at"] = now_utc.isoformat()
    report_data["version"] = settings.APP_VERSION

    if "users" in request.sections:
        users = _limited_rows(select(User).order_by(User.created_at.desc()), "users")
        report_data["users"] = [
            {
                "id": u.id,
                "username": u.username,
                "email": u.email,
                "role": u.role.value if u.role else "patient",
                "is_active": _is_truthy_flag(u.is_active),
                "created_at": u.created_at.isoformat() if u.created_at else "",
            }
            for (u,) in users
        ]

    if "consultations" in request.sections:
        # 仅取元数据列并限制行数：Consultation 实体含完整对话 messages JSON，
        # 全量加载会造成百倍内存放大（与 users/knowledge 段的导出策略一致）
        consultations = _limited_rows(
            select(
                Consultation.id,
                Consultation.user_id,
                Consultation.agent_type,
                Consultation.status,
                Consultation.created_at,
            ).order_by(Consultation.created_at.desc()),
            "consultations",
        )
        report_data["consultations"] = [
            {
                "id": c.id,
                "user_id": c.user_id,
                "agent_type": c.agent_type.value if c.agent_type else "",
                "status": c.status.value if c.status else "",
                "created_at": c.created_at.isoformat() if c.created_at else "",
            }
            for c in consultations
        ]

    if "knowledge" in request.sections:
        docs = _limited_rows(
            select(KnowledgeDocument).order_by(KnowledgeDocument.created_at.desc()),
            "knowledge_documents",
        )
        report_data["knowledge_documents"] = [
            {
                "id": d.id,
                "title": d.title,
                "source": d.source,
                "file_type": d.file_type or "",
                "is_indexed": _is_truthy_flag(d.is_indexed),
                "file_size": d.file_size or 0,
                "created_at": d.created_at.isoformat() if d.created_at else "",
            }
            for (d,) in docs
        ]

    if "system" in request.sections:
        report_data["system"] = {
            "version": settings.APP_VERSION,
            "environment": settings.ENVIRONMENT,
            "uptime_seconds": int(time.time() - _STARTUP_TIME),
            "exported_at": now_utc.isoformat(),
        }

    if request.format == "csv":
        # 生成 CSV（对每个单元格做公式注入防护）
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["Section", "Field", "Value"])

        for section, data in report_data.items():
            if isinstance(data, list):
                for item in data:
                    for k, v in item.items():
                        writer.writerow([
                            _sanitize_csv_cell(section),
                            _sanitize_csv_cell(k),
                            _sanitize_csv_cell(v),
                        ])
            elif isinstance(data, dict):
                for k, v in data.items():
                    writer.writerow([
                        _sanitize_csv_cell(section),
                        _sanitize_csv_cell(k),
                        _sanitize_csv_cell(v),
                    ])

        output.seek(0)
        filename = f"system_report_{now_utc.strftime('%Y%m%d_%H%M%S')}.csv"
        return StreamingResponse(
            iter([output.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename={filename}"}
        )
    else:
        # JSON 格式
        filename = f"system_report_{now_utc.strftime('%Y%m%d_%H%M%S')}.json"
        content = json.dumps(report_data, ensure_ascii=False, indent=2)
        return StreamingResponse(
            iter([content]),
            media_type="application/json",
            headers={"Content-Disposition": f"attachment; filename={filename}"}
        )
