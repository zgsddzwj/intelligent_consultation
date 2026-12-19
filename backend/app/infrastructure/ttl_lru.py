"""通用线程安全 TTL + LRU 缓存

供 Neo4jClient、HybridSearch、KnowledgeGraphRetriever 等模块复用，
避免多份相似的 OrderedDict 缓存实现及失效/并发缺陷。
"""
import fnmatch
import threading
import time
from collections import OrderedDict
from typing import Any, Dict, Optional, Tuple


_MISS = object()


class TTLLRUCache:
    """支持 TTL、LRU 淘汰以及基于原始文本/通配符失效的线程安全缓存。"""

    def __init__(self, max_size: int = 256, default_ttl: int = 300):
        self._cache: OrderedDict[str, Tuple[Any, float, str]] = OrderedDict()
        self._max_size = max(1, max_size)
        self._default_ttl = default_ttl
        self._lock = threading.RLock()
        self._hits = 0
        self._misses = 0

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            entry = self._cache.get(key)
            if entry is None:
                self._misses += 1
                return default
            value, expires_at, _tag = entry
            if time.time() >= expires_at:
                del self._cache[key]
                self._misses += 1
                return default
            self._cache.move_to_end(key)
            self._hits += 1
            return value

    def get_or_miss(self, key: str) -> Any:
        """与 get 相同，但未命中时返回内部 _MISS 哨兵（可区分缓存值 None）。"""
        return self.get(key, _MISS)

    def set(self, key: str, value: Any, ttl: Optional[int] = None, tag: str = "") -> None:
        effective_ttl = self._default_ttl if ttl is None else ttl
        if effective_ttl <= 0:
            self.delete(key)
            return
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
            elif len(self._cache) >= self._max_size:
                self._cache.popitem(last=False)
            self._cache[key] = (value, time.time() + effective_ttl, tag or key)

    def delete(self, key: str) -> bool:
        with self._lock:
            if key in self._cache:
                del self._cache[key]
                return True
            return False

    def invalidate_pattern(self, pattern: str) -> int:
        """按子串或 fnmatch 通配符匹配 key 或 tag 并删除条目。"""
        with self._lock:
            has_glob = any(ch in pattern for ch in "*?[")
            to_remove = [
                k
                for k, (_val, _exp, tag) in self._cache.items()
                if (
                    (fnmatch.fnmatch(k, pattern) or fnmatch.fnmatch(tag, pattern))
                    if has_glob
                    else (pattern in k or pattern in tag)
                )
            ]
            for k in to_remove:
                del self._cache[k]
            return len(to_remove)

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()

    def get_stats(self) -> Dict[str, Any]:
        with self._lock:
            total = self._hits + self._misses
            return {
                "size": len(self._cache),
                "max_size": self._max_size,
                "ttl": self._default_ttl,
                "hits": self._hits,
                "misses": self._misses,
                "hit_rate": round(self._hits / total * 100, 2) if total > 0 else 0.0,
            }
