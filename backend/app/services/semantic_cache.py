"""语义缓存系统 - 基于embedding相似度缓存LLM响应"""
from typing import Dict, List, Any, Optional
import threading
import time
import numpy as np
import json
from app.services.redis_service import redis_service
from app.services.milvus_service import get_milvus_service
from app.knowledge.rag.embedder import Embedder
from app.config import get_settings
from app.utils.logger import app_logger

settings = get_settings()


class SemanticCache:
    """语义缓存 - 基于embedding相似度"""
    
    def __init__(self):
        # 节流flush时间戳与锁
        self._last_flush_at = 0.0
        self._flush_lock = threading.Lock()
        self.use_milvus = False
        self.collection = None
        self.embedder = Embedder()
        self.similarity_threshold = settings.LLM_SEMANTIC_CACHE_THRESHOLD
        self.cache_collection_name = "llm_semantic_cache"
        self._init_cache_collection()
    
    def _init_cache_collection(self):
        """初始化缓存集合"""
        try:
            milvus_service = get_milvus_service()
            if not milvus_service or not milvus_service._ensure_connection():
                app_logger.warning("Milvus服务不可用，语义缓存将使用Redis降级")
                self.use_milvus = False
                return
            
            # 检查集合是否存在
            from pymilvus import Collection, FieldSchema, CollectionSchema, DataType, utility
            
            if utility.has_collection(self.cache_collection_name):
                self.collection = Collection(self.cache_collection_name)
            else:
                # 创建集合
                fields = [
                    FieldSchema(name="id", dtype=DataType.INT64, is_primary=True, auto_id=True),
                    FieldSchema(name="query_embedding", dtype=DataType.FLOAT_VECTOR, dim=1024),  # 硅基流动 embedding维度
                    FieldSchema(name="query_text", dtype=DataType.VARCHAR, max_length=1000),
                    FieldSchema(name="response", dtype=DataType.VARCHAR, max_length=10000),
                    FieldSchema(name="metadata", dtype=DataType.JSON),
                    FieldSchema(name="timestamp", dtype=DataType.INT64)
                ]
                schema = CollectionSchema(fields, "LLM语义缓存集合")
                self.collection = Collection(self.cache_collection_name, schema)
                
                # 创建索引
                index_params = {
                    "metric_type": "COSINE",
                    "index_type": "IVF_FLAT",
                    "params": {"nlist": 128}
                }
                self.collection.create_index(
                    field_name="query_embedding",
                    index_params=index_params
                )
                app_logger.info(f"语义缓存集合已创建: {self.cache_collection_name}")
            
            self.collection.load()
            self.use_milvus = True
            
        except Exception as e:
            app_logger.warning(f"初始化Milvus语义缓存失败，将使用Redis降级: {e}")
            self.use_milvus = False
    
    def get(self, query: str, top_k: int = 1) -> Optional[Dict[str, Any]]:
        """
        从语义缓存中获取相似查询的响应
        
        Args:
            query: 查询文本
            top_k: 返回最相似的k个结果
        
        Returns:
            缓存结果，如果没有找到相似的结果则返回None
        """
        if not settings.LLM_SEMANTIC_CACHE_ENABLED:
            return None
        
        try:
            # 生成查询embedding
            query_embedding = self.embedder.embed_query(query)
            if not query_embedding:
                return None
            
            if self.use_milvus:
                return self._get_from_milvus(query_embedding, top_k)
            else:
                return self._get_from_redis(query, query_embedding, top_k)
                
        except Exception as e:
            app_logger.warning(f"语义缓存查询失败: {e}")
            return None
    
    def _get_from_milvus(self, query_embedding: List[float], top_k: int) -> Optional[Dict[str, Any]]:
        """从Milvus获取缓存"""
        try:
            search_params = {"metric_type": "COSINE", "params": {"nprobe": 10}}
            results = self.collection.search(
                data=[query_embedding],
                anns_field="query_embedding",
                param=search_params,
                limit=top_k,
                output_fields=["query_text", "response", "metadata", "timestamp"]
            )
            
            if results and len(results[0]) > 0:
                # 检查相似度
                hit = results[0][0]
                similarity = hit.score
                
                if similarity >= self.similarity_threshold:
                    app_logger.info(f"语义缓存命中，相似度: {similarity:.3f}")
                    return {
                        "response": hit.entity.get("response"),
                        "metadata": hit.entity.get("metadata", {}),
                        "similarity": similarity,
                        "query_text": hit.entity.get("query_text")
                    }
            
            return None
            
        except Exception as e:
            app_logger.warning(f"Milvus语义缓存查询失败: {e}")
            return None
    
    def _get_from_redis(self, query: str, query_embedding: List[float], top_k: int) -> Optional[Dict[str, Any]]:
        """从Redis获取缓存（降级方案，使用SCAN避免阻塞，向量化批量计算相似度）"""
        try:
            from app.infrastructure.cache import _scan_keys
            cache_keys = _scan_keys("semantic_cache:*", count=200)

            # 批量收集有效的缓存数据
            valid_entries = []
            for key in cache_keys[:100]:  # 限制检查数量
                try:
                    cached_data = redis_service.get_json(key)
                    if not cached_data:
                        continue

                    cached_embedding = cached_data.get("embedding")
                    if not cached_embedding:
                        continue

                    valid_entries.append(cached_data)
                except Exception:
                    continue

            if not valid_entries:
                return None

            # 向量化批量计算余弦相似度
            query_vec = np.array(query_embedding).flatten()

            # 构建嵌入矩阵 (N, D)
            embeddings_matrix = np.array([
                np.array(entry["embedding"]).flatten()
                for entry in valid_entries
            ])

            # 维度不匹配的条目直接跳过
            if embeddings_matrix.shape[1] != query_vec.shape[0]:
                # 逐条过滤维度匹配的
                valid_entries = [
                    entry for entry in valid_entries
                    if len(np.array(entry["embedding"]).flatten()) == query_vec.shape[0]
                ]
                if not valid_entries:
                    return None
                embeddings_matrix = np.array([
                    np.array(entry["embedding"]).flatten()
                    for entry in valid_entries
                ])

            # 批量计算余弦相似度: cos_sim = (A · B) / (||A|| * ||B||)
            dot_products = embeddings_matrix @ query_vec
            norms = np.linalg.norm(embeddings_matrix, axis=1) * np.linalg.norm(query_vec)
            # 避免除零
            norms = np.where(norms == 0, 1e-10, norms)
            similarities = dot_products / norms

            # 找到最高相似度且超过阈值的条目
            best_idx = int(np.argmax(similarities))
            best_similarity = float(similarities[best_idx])

            if best_similarity >= self.similarity_threshold:
                best_match_entry = valid_entries[best_idx]
                app_logger.info(f"Redis语义缓存命中，相似度: {best_similarity:.3f}")
                return {
                    "response": best_match_entry.get("response"),
                    "metadata": best_match_entry.get("metadata", {}),
                    "similarity": best_similarity,
                    "query_text": best_match_entry.get("query_text")
                }

            return None

        except Exception as e:
            app_logger.warning(f"Redis语义缓存查询失败: {e}")
            return None
    
    def set(self, query: str, response: str, metadata: Optional[Dict[str, Any]] = None):
        """
        将查询和响应存储到语义缓存
        
        Args:
            query: 查询文本
            response: LLM响应
            metadata: 元数据（如模型、参数等）
        """
        if not settings.LLM_SEMANTIC_CACHE_ENABLED:
            return
        
        try:
            # 生成查询embedding
            query_embedding = self.embedder.embed_query(query)
            if not query_embedding:
                return
            
            import time
            timestamp = int(time.time())
            
            if self.use_milvus:
                self._set_to_milvus(query, query_embedding, response, metadata, timestamp)
            else:
                self._set_to_redis(query, query_embedding, response, metadata, timestamp)
                
        except Exception as e:
            app_logger.warning(f"语义缓存存储失败: {e}")
    
    def _set_to_milvus(self, query: str, query_embedding: List[float], 
                       response: str, metadata: Dict[str, Any], timestamp: int):
        """存储到Milvus"""
        try:
            data = [{
                "query_embedding": query_embedding,
                "query_text": query[:1000],  # 限制长度
                "response": response[:10000],  # 限制长度
                "metadata": metadata or {},
                "timestamp": timestamp
            }]
            
            self.collection.insert(data)
            # Milvus flush是同步重操作（强制段封存），逐条写入都flush会显著拖慢写入；
            # 节流为最多60秒一次，未flush的数据最长约60秒后才可被检索——对缓存场景可接受
            self._flush_throttled()
            app_logger.debug(f"语义缓存已存储到Milvus: {query[:50]}...")
            
        except Exception as e:
            app_logger.warning(f"Milvus语义缓存存储失败: {e}")
    
    def _flush_throttled(self, interval_seconds: float = 60.0):
        """按时间间隔节流执行 collection.flush()（线程安全）"""
        with self._flush_lock:
            now = time.time()
            if now - self._last_flush_at < interval_seconds:
                return
            try:
                self.collection.flush()
                self._last_flush_at = now
            except Exception as e:
                app_logger.debug(f"语义缓存flush失败（不影响写入）: {e}")

    def _set_to_redis(self, query: str, query_embedding: List[float],
                      response: str, metadata: Dict[str, Any], timestamp: int):
        """存储到Redis（降级方案）"""
        try:
            import hashlib
            # 使用query的hash作为key的一部分
            query_hash = hashlib.md5(query.encode()).hexdigest()
            cache_key = f"semantic_cache:{query_hash}"
            
            cache_data = {
                "query_text": query,
                "embedding": query_embedding,
                "response": response,
                "metadata": metadata or {},
                "timestamp": timestamp
            }
            
            # 设置较长的TTL（7天）
            redis_service.set_json(cache_key, cache_data, ttl=7 * 24 * 3600)
            app_logger.debug(f"语义缓存已存储到Redis: {query[:50]}...")
            
        except Exception as e:
            app_logger.warning(f"Redis语义缓存存储失败: {e}")
    
    def _cosine_similarity(self, vec1: List[float], vec2: List[float]) -> float:
        """计算余弦相似度"""
        try:
            v1 = np.array(vec1, dtype=np.float32).flatten()
            v2 = np.array(vec2, dtype=np.float32).flatten()
            
            # 维度不一致时返回0
            if v1.shape != v2.shape:
                return 0.0
            
            # 使用np.dot和np.linalg.norm的向量化计算
            dot_product = np.dot(v1, v2)
            norms = np.linalg.norm(v1) * np.linalg.norm(v2)
            
            if norms == 0:
                return 0.0
            
            return float(dot_product / norms)
        except Exception as e:
            app_logger.warning(f"计算余弦相似度失败: {e}")
            return 0.0
    
    def clear(self, older_than_days: int = 30):
        """清理旧缓存（使用SCAN避免阻塞）"""
        try:
            import time
            cutoff_timestamp = int(time.time()) - (older_than_days * 24 * 3600)
            
            if self.use_milvus and getattr(self, "collection", None):
                try:
                    expr = f"timestamp < {cutoff_timestamp}"
                    self.collection.delete(expr)
                    self.collection.flush()
                    app_logger.info(f"Milvus 语义缓存已清理（删除 timestamp < {cutoff_timestamp} 的条目）")
                except Exception as e:
                    app_logger.warning(f"Milvus 缓存清理失败: {e}")
            else:
                # Redis清理 - 使用SCAN替代KEYS
                from app.infrastructure.cache import _scan_keys
                cache_keys = _scan_keys("semantic_cache:*", count=200)
                cleared = 0
                for key in cache_keys:
                    try:
                        cached_data = redis_service.get_json(key)
                        if cached_data and cached_data.get("timestamp", 0) < cutoff_timestamp:
                            redis_service.delete(key)
                            cleared += 1
                    except Exception:
                        continue
                app_logger.info(f"清理了 {cleared} 个旧缓存项")
                
        except Exception as e:
            app_logger.warning(f"缓存清理失败: {e}")


# 全局实例
semantic_cache = SemanticCache()

