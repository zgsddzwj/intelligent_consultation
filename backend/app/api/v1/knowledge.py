"""知识库API"""
from fastapi import APIRouter, UploadFile, File, HTTPException, Depends, Response
from pydantic import BaseModel
from typing import List, Dict, Any, Optional
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.dependencies import get_db, require_roles, ServiceFactory
from app.services.milvus_service import get_milvus_service
from app.services.object_storage import object_storage_service
from app.models.knowledge import KnowledgeDocument
from app.config import get_settings
from app.utils.logger import app_logger
import os
import asyncio
import tempfile
from pathlib import Path

# 知识库写入/删除/图谱变更仅限管理员与医生角色（防止匿名篡改医疗知识库）
require_kg_editor = require_roles("admin", "doctor")

router = APIRouter()
settings = get_settings()


def _get_hybrid_search():
    """检索栈走ServiceFactory单例（旧实现模块导入期重建一套Embedder/检索器，内存翻倍）"""
    return ServiceFactory.get_hybrid_search()


def _get_document_processor():
    return ServiceFactory.get_document_processor()


def _get_embedder():
    return ServiceFactory.get_embedder()


class SearchRequest(BaseModel):
    """搜索请求"""
    query: str
    top_k: int = 5


class SearchResponse(BaseModel):
    """搜索响应"""
    query: str
    results: List[Dict[str, Any]]
    count: int


class GraphQueryRequest(BaseModel):
    """知识图谱查询请求"""
    operation: str
    parameters: Dict[str, Any]


class GraphVisualizationRequest(BaseModel):
    """知识图谱可视化请求"""
    department: Optional[str] = None
    disease: Optional[str] = None
    depth: int = 2  # 查询深度


class KGEntityCreateRequest(BaseModel):
    """知识图谱实体创建请求"""
    entity_type: str  # Disease | Symptom | Drug | Examination | Department
    name: str
    properties: Optional[Dict[str, Any]] = None


class KGEntityDeleteRequest(BaseModel):
    """知识图谱实体删除请求"""
    entity_type: str
    name: str


class KGRelationshipCreateRequest(BaseModel):
    """知识图谱关系创建请求"""
    from_type: str
    from_name: str
    rel_type: str  # HAS_SYMPTOM | TREATED_BY | REQUIRES_EXAM | BELONGS_TO | INTERACTS_WITH | CONTRAINDICATED_FOR
    to_type: str
    to_name: str
    properties: Optional[Dict[str, Any]] = None


@router.post("/documents")
async def upload_document(
    file: UploadFile = File(...),
    source: str = "unknown",
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_kg_editor),
):
    """上传文档（存储到对象存储）"""
    try:
        # 1. 验证文件大小
        file_content = await file.read()
        file_size = len(file_content)
        
        if file_size > settings.MAX_UPLOAD_SIZE:
            raise HTTPException(
                status_code=400,
                detail=f"文件大小超过限制: {file_size} > {settings.MAX_UPLOAD_SIZE}"
            )
        
        # 2. 上传到对象存储
        content_type = file.content_type or "application/octet-stream"
        upload_result = await asyncio.to_thread(
            object_storage_service.upload_document,
            file_data=file_content,
            filename=file.filename,
            content_type=content_type
        )
        
        object_key = upload_result["object_key"]
        storage_type = upload_result["storage_type"]
        storage_bucket = upload_result.get("bucket", "")
        
        # 3. 处理文档（临时下载到本地处理）
        temp_file_path = None
        try:
            # 创建临时文件
            with tempfile.NamedTemporaryFile(delete=False, suffix=Path(file.filename).suffix) as temp_file:
                temp_file.write(file_content)
                temp_file_path = temp_file.name
            
            # 处理文档（文档解析为CPU/IO密集操作，移入线程池）
            chunks = await asyncio.to_thread(
                _get_document_processor().process_document, temp_file_path, source=source
            )

        finally:
            # 清理临时文件
            if temp_file_path and os.path.exists(temp_file_path):
                os.unlink(temp_file_path)

        if not chunks:
            # 如果处理失败，删除已上传的文件（阻塞IO移入线程池）
            await asyncio.to_thread(object_storage_service.delete_document, object_key)
            raise HTTPException(status_code=400, detail="文档处理失败，无法提取内容")
        
        # 4. 向量化并存储（嵌入计算密集，移入线程池）
        texts = [chunk["text"] for chunk in chunks]
        embedder = _get_embedder()
        vectors = await asyncio.to_thread(embedder.embed, texts)
        
        # 5. 创建文档记录
        doc = KnowledgeDocument(
            title=file.filename,
            source=source,
            file_path=None,  # 不再使用本地路径
            object_storage_key=object_key,
            storage_type=storage_type,
            storage_bucket=storage_bucket,
            file_size=file_size,
            file_type=os.path.splitext(file.filename or "")[1],
            content="\n\n".join(texts),
            is_indexed="0"
        )
        db.add(doc)
        db.commit()
        db.refresh(doc)
        
        # 6. 插入向量数据库（成功后再将 is_indexed 置为 "1"）
        document_ids = [doc.id] * len(chunks)
        sources = [chunk["source"] for chunk in chunks]
        metadatas = [chunk["metadata"] for chunk in chunks]
        
        milvus = get_milvus_service()
        vector_ids = await asyncio.to_thread(
            milvus.insert,
            vectors=vectors,
            texts=texts,
            document_ids=document_ids,
            sources=sources,
            metadatas=metadatas
        )
        
        # 7. 更新文档的向量ID与索引完成标记
        doc.vector_id = str(vector_ids[0]) if vector_ids else None
        doc.is_indexed = "1"
        db.commit()
        
        # 8. 事件驱动：从文档中抽取实体并增量更新知识图谱（内部含LLM调用，移入线程池）
        kg_update_stats = None
        try:
            from app.services.kg_update_service import get_kg_update_service
            kg_service = get_kg_update_service()
            doc_text = "\n\n".join(texts)
            kg_update_stats = await asyncio.to_thread(
                kg_service.update_from_document, doc_text, source=file.filename
            )
            app_logger.info(f"文档上传触发KG更新: {kg_update_stats.get('entities_created', 0)} 实体, {kg_update_stats.get('relationships_created', 0)} 关系")
        except Exception as kg_err:
            app_logger.warning(f"文档上传后KG更新失败（不影响文档索引）: {kg_err}")
        
        return {
            "document_id": doc.id,
            "title": doc.title,
            "chunks_count": len(chunks),
            "status": "indexed",
            "object_storage_key": object_key,
            "storage_type": storage_type,
            "file_size": file_size,
            "kg_update": kg_update_stats
        }
        
    except HTTPException:
        raise
    except Exception as e:
        app_logger.error(f"上传文档失败: {e}")
        raise HTTPException(status_code=500, detail="文档上传失败，请稍后重试")


@router.get("/documents/{document_id}/download")
async def download_document(
    document_id: int,
    use_presigned_url: bool = False,
    expires: int = 3600,
    db: Session = Depends(get_db)
):
    """下载文档"""
    try:
        # 查询文档
        doc = db.scalar(select(KnowledgeDocument).where(KnowledgeDocument.id == document_id))
        if not doc:
            raise HTTPException(status_code=404, detail="文档不存在")

        # 如果使用预签名URL
        if use_presigned_url and doc.object_storage_key:
            url = await asyncio.to_thread(
                object_storage_service.get_download_url, doc.object_storage_key, expires
            )
            return {"download_url": url, "expires_in": expires}

        # 直接下载（对象存储/本地文件均为阻塞IO，移入线程池）
        if doc.object_storage_key:
            file_data = await asyncio.to_thread(
                object_storage_service.download_document, doc.object_storage_key
            )
        elif doc.file_path and os.path.exists(doc.file_path):
            # 向后兼容：从本地文件系统读取
            file_data = await asyncio.to_thread(Path(doc.file_path).read_bytes)
        else:
            raise HTTPException(status_code=404, detail="文档文件不存在")
        
        # 返回文件流（使用 RFC 5987 UTF-8 filename* 避免中文文件名触发 latin-1 编码异常）
        from urllib.parse import quote
        encoded_title = quote(doc.title or f"document_{doc.id}")
        ascii_fallback = f"document_{doc.id}{os.path.splitext(doc.title or '')[1]}"
        return Response(
            content=file_data,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{encoded_title}"
            }
        )
        
    except HTTPException:
        raise
    except Exception as e:
        app_logger.error(f"下载文档失败: {e}")
        raise HTTPException(status_code=500, detail="文档下载失败，请稍后重试")


@router.delete("/documents/{document_id}")
async def delete_document(
    document_id: int,
    delete_vectors: bool = True,
    db: Session = Depends(get_db),
    current_user: dict = Depends(require_kg_editor),
):
    """删除文档"""
    try:
        # 查询文档
        doc = db.scalar(select(KnowledgeDocument).where(KnowledgeDocument.id == document_id))
        if not doc:
            raise HTTPException(status_code=404, detail="文档不存在")

        # 1. 删除对象存储中的文件（阻塞IO，移入线程池）
        if doc.object_storage_key:
            try:
                await asyncio.to_thread(object_storage_service.delete_document, doc.object_storage_key)
            except Exception as e:
                app_logger.warning(f"删除对象存储文件失败: {e}")

        # 2. 删除本地文件（向后兼容）
        if doc.file_path and os.path.exists(doc.file_path):
            try:
                os.unlink(doc.file_path)
            except Exception as e:
                app_logger.warning(f"删除本地文件失败: {e}")

        # 3. 删除Milvus中的向量（可选，阻塞IO移入线程池）
        if delete_vectors:
            try:
                milvus = get_milvus_service()
                # 尝试删除向量，服务内部会自动处理重连
                await asyncio.to_thread(milvus.delete_by_document_id, doc.id)
                app_logger.info(f"已删除文档 {doc.id} 在 Milvus 中的向量")
            except Exception as e:
                app_logger.warning(f"删除向量失败（文档仍会从库中删除）: {e}")
        
        # 4. 删除数据库记录
        db.delete(doc)
        db.commit()
        
        return {
            "document_id": document_id,
            "status": "deleted",
            "message": "文档已删除"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        app_logger.error(f"删除文档失败: {e}")
        db.rollback()
        raise HTTPException(status_code=500, detail="文档删除失败，请稍后重试")


@router.post("/search", response_model=SearchResponse)
async def search_knowledge(request: SearchRequest):
    """搜索知识库"""
    try:
        # 混合检索（BM25 + 向量）为CPU/IO密集操作，移入线程池避免阻塞事件循环
        searcher = _get_hybrid_search()
        results = await asyncio.to_thread(
            searcher.hybrid_search, request.query, top_k=request.top_k
        )
        
        return SearchResponse(
            query=request.query,
            results=results,
            count=len(results)
        )
    except Exception as e:
        app_logger.error(f"搜索失败: {e}")
        raise HTTPException(status_code=500, detail="搜索失败，请稍后重试")


@router.post("/graph/query")
async def query_knowledge_graph(request: GraphQueryRequest):
    """查询知识图谱"""
    try:
        from app.knowledge.graph.neo4j_client import get_neo4j_client
        from app.knowledge.graph.queries import CypherQueries
        
        queries = CypherQueries()
        
        if request.operation == "get_disease_info":
            disease_name = request.parameters.get("disease_name")
            query = queries.find_disease_by_name(disease_name)
            neo4j = get_neo4j_client()
            result = neo4j.execute_query(query, {"name": disease_name})
            return {"operation": request.operation, "result": result}
        
        elif request.operation == "get_drug_info":
            drug_name = request.parameters.get("drug_name")
            query = "MATCH (d:Drug {name: $drug_name}) RETURN d"
            neo4j = get_neo4j_client()
            result = neo4j.execute_query(query, {"drug_name": drug_name})
            return {"operation": request.operation, "result": result}
        
        else:
            raise HTTPException(status_code=400, detail=f"不支持的操作: {request.operation}")
            
    except HTTPException:
        raise
    except Exception as e:
        app_logger.error(f"知识图谱查询失败: {e}")
        raise HTTPException(status_code=500, detail="知识图谱查询失败，请稍后重试")


@router.post("/graph/visualization")
async def get_graph_visualization(request: GraphVisualizationRequest):
    """获取知识图谱可视化数据"""
    try:
        from app.knowledge.graph.neo4j_client import get_neo4j_client
        from app.knowledge.graph.queries import CypherQueries
        
        queries = CypherQueries()
        nodes = []
        links = []
        node_ids = set()
        link_ids = set()
        
        neo4j = get_neo4j_client()
        
        # 构建Cypher查询
        if request.department:
            # 按科室查询
            query = queries.get_department_graph(request.department, request.depth)
            result = neo4j.execute_query(query, {"dept_name": request.department})
        elif request.disease:
            # 按疾病查询
            query = f"""
            MATCH (d:Disease {{name: $disease}})
            OPTIONAL MATCH (d)-[:HAS_SYMPTOM]->(s:Symptom)
            OPTIONAL MATCH (d)-[:TREATED_BY]->(drug:Drug)
            OPTIONAL MATCH (d)-[:REQUIRES_EXAM]->(exam:Examination)
            OPTIONAL MATCH (s)-[:BELONGS_TO]->(dept:Department)
            WITH d, s, drug, exam, dept
            LIMIT 100
            RETURN d, s, drug, exam, dept
            """
            result = neo4j.execute_query(query, {"disease": request.disease})
        else:
            # 查询所有科室及其关联
            query = queries.get_all_graph_data(200)
            result = neo4j.execute_query(query, {})
        
        # 转换为可视化格式
        for record in result:
            # 处理节点和关系
            dept = record.get('dept')
            symptom = record.get('s')
            disease = record.get('d')
            drug = record.get('drug')
            exam = record.get('exam')
            
            # 添加科室节点
            if dept and dept.get('name'):
                node_id = f"dept_{dept['name']}"
                if node_id not in node_ids:
                    node_ids.add(node_id)
                    nodes.append({
                        "id": node_id,
                        "label": dept['name'],
                        "type": "Department",
                        "properties": dict(dept)
                    })
            
            # 添加症状节点
            if symptom and symptom.get('name'):
                node_id = f"symptom_{symptom['name']}"
                if node_id not in node_ids:
                    node_ids.add(node_id)
                    nodes.append({
                        "id": node_id,
                        "label": symptom['name'],
                        "type": "Symptom",
                        "properties": dict(symptom)
                    })
                
                # 添加症状-科室关系
                if dept and dept.get('name'):
                    link_id = f"{node_id}_belongs_to_dept_{dept['name']}"
                    if link_id not in link_ids:
                        link_ids.add(link_id)
                        links.append({
                            "source": node_id,
                            "target": f"dept_{dept['name']}",
                            "label": "所属科室"
                        })
            
            # 添加疾病节点
            if disease and disease.get('name'):
                node_id = f"disease_{disease['name']}"
                if node_id not in node_ids:
                    node_ids.add(node_id)
                    nodes.append({
                        "id": node_id,
                        "label": disease['name'],
                        "type": "Disease",
                        "properties": dict(disease)
                    })
                
                # 添加疾病-症状关系
                if symptom and symptom.get('name'):
                    link_id = f"{node_id}_has_symptom_{symptom['name']}"
                    if link_id not in link_ids:
                        link_ids.add(link_id)
                        links.append({
                            "source": node_id,
                            "target": f"symptom_{symptom['name']}",
                            "label": "有症状"
                        })
            
            # 添加药物节点
            if drug and drug.get('name'):
                node_id = f"drug_{drug['name']}"
                if node_id not in node_ids:
                    node_ids.add(node_id)
                    nodes.append({
                        "id": node_id,
                        "label": drug['name'],
                        "type": "Drug",
                        "properties": dict(drug)
                    })
                
                # 添加疾病-药物关系
                if disease and disease.get('name'):
                    link_id = f"disease_{disease['name']}_treated_by_{drug['name']}"
                    if link_id not in link_ids:
                        link_ids.add(link_id)
                        links.append({
                            "source": f"disease_{disease['name']}",
                            "target": node_id,
                            "label": "用药物治疗"
                        })
            
            # 添加检查节点
            if exam and exam.get('name'):
                node_id = f"exam_{exam['name']}"
                if node_id not in node_ids:
                    node_ids.add(node_id)
                    nodes.append({
                        "id": node_id,
                        "label": exam['name'],
                        "type": "Examination",
                        "properties": dict(exam)
                    })
                
                # 添加疾病-检查关系
                if disease and disease.get('name'):
                    link_id = f"disease_{disease['name']}_requires_exam_{exam['name']}"
                    if link_id not in link_ids:
                        link_ids.add(link_id)
                        links.append({
                            "source": f"disease_{disease['name']}",
                            "target": node_id,
                            "label": "需要检查"
                        })
        
        return {
            "nodes": nodes,
            "links": links
        }
        
    except ConnectionError as e:
        # Neo4j 不可用时降级返回空数据，前端展示友好提示
        app_logger.warning(f"Neo4j不可用，返回空图谱数据: {e}")
        return {"nodes": [], "links": [], "neo4j_available": False}
    except Exception as e:
        app_logger.error(f"获取图谱可视化数据失败: {e}")
        raise HTTPException(status_code=500, detail="获取图谱可视化数据失败，请稍后重试")


@router.get("/graph/departments")
async def get_departments():
    """获取所有科室列表"""
    try:
        from app.knowledge.graph.neo4j_client import get_neo4j_client
        
        query = "MATCH (d:Department) RETURN d.name as name, d.description as description ORDER BY d.name"
        neo4j = get_neo4j_client()
        result = neo4j.execute_query(query, {})
        
        return {
            "departments": [
                {"name": r.get("name"), "description": r.get("description")}
                for r in result
            ]
        }
    except Exception as e:
        # Neo4j连接失败时，返回空列表而不是抛出异常（降级策略）
        app_logger.warning(f"获取科室列表失败（Neo4j可能未连接），返回空列表: {e}")
        return {
            "departments": []
        }


# ==================== 知识图谱实时更新 API ====================

@router.post("/graph/entities")
async def add_kg_entity(
    request: KGEntityCreateRequest,
    current_user: dict = Depends(require_kg_editor),
):
    """添加或更新知识图谱实体（MERGE 语义，幂等）
    
    支持的实体类型：Disease, Symptom, Drug, Examination, Department
    """
    from app.services.kg_update_service import get_kg_update_service
    try:
        service = get_kg_update_service()
        result = service.add_entity(request.entity_type, request.name, request.properties)
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        app_logger.error(f"添加KG实体失败: {e}")
        raise HTTPException(status_code=500, detail="知识图谱更新失败，请稍后重试")


@router.delete("/graph/entities")
async def delete_kg_entity(
    request: KGEntityDeleteRequest,
    current_user: dict = Depends(require_kg_editor),
):
    """删除知识图谱实体及其所有关联关系"""
    from app.services.kg_update_service import get_kg_update_service
    try:
        service = get_kg_update_service()
        result = service.delete_entity(request.entity_type, request.name)
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        app_logger.error(f"删除KG实体失败: {e}")
        raise HTTPException(status_code=500, detail="知识图谱更新失败，请稍后重试")


@router.post("/graph/relationships")
async def add_kg_relationship(
    request: KGRelationshipCreateRequest,
    current_user: dict = Depends(require_kg_editor),
):
    """添加知识图谱关系（MERGE 语义，幂等）
    
    支持的关系类型：HAS_SYMPTOM, TREATED_BY, REQUIRES_EXAM, BELONGS_TO, INTERACTS_WITH, CONTRAINDICATED_FOR
    """
    from app.services.kg_update_service import get_kg_update_service
    try:
        service = get_kg_update_service()
        result = service.add_relationship(
            request.from_type, request.from_name,
            request.rel_type,
            request.to_type, request.to_name,
            request.properties
        )
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        app_logger.error(f"添加KG关系失败: {e}")
        raise HTTPException(status_code=500, detail="知识图谱更新失败，请稍后重试")


@router.post("/graph/update-from-text")
async def update_kg_from_text(
    text: str,
    source: str = "manual",
    current_user: dict = Depends(require_kg_editor),
):
    """从文本中抽取医疗实体并增量更新知识图谱
    
    适用于用户提交一段医疗文本，系统自动识别实体并更新知识图谱。
    """
    from app.services.kg_update_service import get_kg_update_service
    try:
        service = get_kg_update_service()
        result = service.update_from_document(text, source=source)
        return result
    except Exception as e:
        app_logger.error(f"文本驱动KG更新失败: {e}")
        raise HTTPException(status_code=500, detail="知识图谱更新失败，请稍后重试")


@router.get("/graph/audit-log")
async def get_kg_audit_log(limit: int = 50):
    """获取知识图谱更新审计日志"""
    from app.services.kg_update_service import get_kg_update_service
    try:
        service = get_kg_update_service()
        logs = service.get_audit_log(limit=limit)
        return {"logs": logs, "count": len(logs)}
    except Exception as e:
        app_logger.error(f"获取KG审计日志失败: {e}")
        raise HTTPException(status_code=500, detail="获取审计日志失败，请稍后重试")
