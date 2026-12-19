"""用户Repository"""
from typing import Optional
from sqlalchemy.orm import Session
from sqlalchemy import select
from app.models.user import User
from app.infrastructure.repositories.base import BaseRepository


class UserRepository(BaseRepository[User]):
    """用户Repository"""
    
    def __init__(self, db: Session):
        super().__init__(User, db)
    
    def get_by_email(self, email: str) -> Optional[User]:
        """根据邮箱获取用户"""
        try:
            stmt = select(User).where(User.email == email)
            return self.db.execute(stmt).scalar_one_or_none()
        except Exception as e:
            self._handle_error("根据邮箱查询用户失败", e)
    
    def get_by_username(self, username: str) -> Optional[User]:
        """根据用户名获取用户"""
        try:
            stmt = select(User).where(User.username == username)
            return self.db.execute(stmt).scalar_one_or_none()
        except Exception as e:
            self._handle_error("根据用户名查询用户失败", e)

