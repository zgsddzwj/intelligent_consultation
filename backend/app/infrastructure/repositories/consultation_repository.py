"""咨询Repository"""
from typing import Optional, List, Dict, Any
from sqlalchemy.orm import Session
from sqlalchemy import select
from app.models.consultation import Consultation, ConsultationStatus, AgentType
from app.infrastructure.repositories.base import BaseRepository


class ConsultationRepository(BaseRepository[Consultation]):
    """咨询Repository"""
    
    def __init__(self, db: Session):
        super().__init__(Consultation, db)
    
    def get_by_user_id(
        self,
        user_id: int,
        skip: int = 0,
        limit: int = 100,
        status: Optional[ConsultationStatus] = None
    ) -> List[Consultation]:
        """根据用户ID获取咨询记录"""
        try:
            stmt = select(Consultation).where(Consultation.user_id == user_id)
            if status:
                stmt = stmt.where(Consultation.status == status)
            stmt = stmt.order_by(Consultation.created_at.desc()).offset(skip).limit(limit)
            return list(self.db.execute(stmt).scalars().all())
        except Exception as e:
            self._handle_error("根据用户ID查询咨询失败", e)
    
    def count_by_user_id(
        self,
        user_id: int,
        status: Optional[ConsultationStatus] = None
    ) -> int:
        """根据用户ID统计咨询记录数"""
        filters = {"user_id": user_id}
        if status:
            filters["status"] = status
        return self.count(filters)
    
    def count_all(self, status: Optional[ConsultationStatus] = None) -> int:
        """统计所有咨询记录数（可选按状态过滤）"""
        filters = {}
        if status:
            filters["status"] = status
        return self.count(filters)
    
    def get_by_agent_type(
        self,
        agent_type: AgentType,
        skip: int = 0,
        limit: int = 100
    ) -> List[Consultation]:
        """根据Agent类型获取咨询记录"""
        try:
            stmt = select(Consultation).where(Consultation.agent_type == agent_type)
            stmt = stmt.order_by(Consultation.created_at.desc()).offset(skip).limit(limit)
            return list(self.db.execute(stmt).scalars().all())
        except Exception as e:
            self._handle_error("根据Agent类型查询咨询失败", e)
    
    def get_active_consultations(self, user_id: Optional[int] = None) -> List[Consultation]:
        """获取进行中的咨询"""
        try:
            stmt = select(Consultation).where(
                Consultation.status == ConsultationStatus.IN_PROGRESS
            )
            if user_id:
                stmt = stmt.where(Consultation.user_id == user_id)
            stmt = stmt.order_by(Consultation.created_at.desc())
            return list(self.db.execute(stmt).scalars().all())
        except Exception as e:
            self._handle_error("查询进行中的咨询失败", e)
    
    def _handle_error(self, message: str, error: Exception):
        """处理错误"""
        from app.utils.logger import app_logger
        from app.common.exceptions import DatabaseException, ErrorCode
        app_logger.error(f"{message}: {error}")
        raise DatabaseException(f"{message}: {str(error)}", error_code=ErrorCode.DATABASE_ERROR)

