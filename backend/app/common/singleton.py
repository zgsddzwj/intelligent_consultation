"""通用线程安全懒加载单例工具（基于 Python 3.11+ 泛型与双检锁）"""
import threading
from typing import Callable, Generic, Optional, TypeVar

T = TypeVar("T")


class ThreadSafeSingleton(Generic[T]):
    """线程安全懒加载单例容器，支持测试环境通过 reset() 重置实例。"""

    def __init__(self, factory: Callable[[], T]):
        self._factory = factory
        self._instance: Optional[T] = None
        self._lock = threading.Lock()

    def get(self) -> T:
        instance = self._instance
        if instance is None:
            with self._lock:
                instance = self._instance
                if instance is None:
                    instance = self._factory()
                    self._instance = instance
        return instance

    def reset(self) -> None:
        with self._lock:
            self._instance = None
