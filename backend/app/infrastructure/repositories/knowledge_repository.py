"""知识库Repository"""
from typing import List
from sqlalchemy.orm import Session
from sqlalchemy import select
from app.models.knowledge import KnowledgeDocument
from app.infrastructure.repositories.base import BaseRepository


class KnowledgeRepository(BaseRepository[KnowledgeDocument]):
    """知识库Repository"""
    
    def __init__(self, db: Session):
        super().__init__(KnowledgeDocument, db)
    
    def get_by_source(self, source: str) -> List[KnowledgeDocument]:
        """根据来源获取文档"""
        try:
            stmt = select(KnowledgeDocument).where(KnowledgeDocument.source == source)
            return list(self.db.execute(stmt).scalars().all())
        except Exception as e:
            self._handle_error("根据来源查询文档失败", e)
    
    def search_by_title(self, keyword: str) -> List[KnowledgeDocument]:
        """根据标题关键词搜索"""
        try:
            stmt = select(KnowledgeDocument).where(KnowledgeDocument.title.contains(keyword))
            return list(self.db.execute(stmt).scalars().all())
        except Exception as e:
            self._handle_error("根据标题搜索文档失败", e)

