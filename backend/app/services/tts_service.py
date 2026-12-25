"""TTS 语音合成服务 — 支持 Edge-TTS / CosyVoice

Edge-TTS: 免费、无需 API Key、140+ 中文音色、音质接近真人。
CosyVoice: 阿里开源、150ms 流式延迟、声音克隆、情感控制。

音频文件存储在本地 VOICE_STORAGE_DIR，并支持 Redis 缓存。
"""
import asyncio
import threading
import hashlib
import json
from pathlib import Path
from typing import Optional

from app.config import get_settings
from app.utils.logger import app_logger
from app.services.redis_service import redis_service

settings = get_settings()


class TTSService:
    """语音合成服务（线程安全单例模式）"""

    _instance: Optional["TTSService"] = None
    _instance_lock = threading.Lock()
    _storage_dir: Path = None
    # 过期文件清理节流：默认每小时最多扫一次目录
    _CLEANUP_INTERVAL_SECONDS = 3600
    _last_cleanup_at: float = 0.0

    def __new__(cls):
        if cls._instance is None:
            with cls._instance_lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._ensure_storage_dir()
        return cls._instance

    def _ensure_storage_dir(self):
        """确保语音文件存储目录存在"""
        self._storage_dir = Path(settings.VOICE_STORAGE_DIR)
        self._storage_dir.mkdir(parents=True, exist_ok=True)

    def _get_cache_key(self, text: str, voice: str, rate: str, volume: str) -> str:
        """生成缓存键"""
        content = f"{text}|{voice}|{rate}|{volume}"
        return f"tts:{hashlib.md5(content.encode()).hexdigest()}"

    def _cleanup_expired_files(self):
        """删除超过 VOICE_CACHE_TTL 的本地语音文件（同步方法，调用方需放入线程池）

        旧实现音频文件只增不删，长期运行磁盘无界增长。
        按 mtime 判定过期，与 Redis 缓存 TTL 保持一致；节流防止每次合成都扫目录。
        """
        import time
        now = time.time()
        if now - self._last_cleanup_at < self._CLEANUP_INTERVAL_SECONDS:
            return
        self._last_cleanup_at = now
        try:
            cutoff = now - settings.VOICE_CACHE_TTL
            removed = 0
            for f in self._storage_dir.iterdir():
                try:
                    if f.is_file() and f.stat().st_mtime < cutoff:
                        f.unlink()
                        removed += 1
                except OSError:
                    continue  # 文件正被播放/权限问题，跳过下次再清
            if removed:
                app_logger.info(f"TTS过期语音文件已清理: {removed} 个（TTL={settings.VOICE_CACHE_TTL}s）")
        except Exception as e:
            app_logger.debug(f"TTS语音文件清理失败（不影响合成）: {e}")

    async def synthesize(
        self,
        text: str,
        voice: Optional[str] = None,
        rate: Optional[str] = None,
        volume: Optional[str] = None,
    ) -> dict:
        """
        文字转语音

        :param text: 待合成文本
        :param voice: 音色名称（如 zh-CN-XiaoxiaoNeural）
        :param rate: 语速 (如 "+0%", "-10%")
        :param volume: 音量 (如 "+0%", "-20%")
        :return: {"audio_url": "url", "duration": 0.0}
        """
        if not settings.TTS_ENABLED:
            return {"audio_url": "", "duration": 0.0, "error": "TTS 服务未启用"}

        voice = voice or settings.TTS_DEFAULT_VOICE
        rate = rate or settings.TTS_DEFAULT_RATE
        volume = volume or settings.TTS_DEFAULT_VOLUME

        # 文本为空直接返回
        if not text or not text.strip():
            return {"audio_url": "", "duration": 0.0, "error": "文本内容为空"}

        # 文本超长截断保护（Edge-TTS 单次合成上限约 3100 字符；先记录原始长度）
        MAX_TTS_TEXT_LENGTH = 3000
        if len(text) > MAX_TTS_TEXT_LENGTH:
            original_len = len(text)
            text = text[:MAX_TTS_TEXT_LENGTH]
            app_logger.warning(f"TTS 文本过长({original_len}字符)，已截断至 {MAX_TTS_TEXT_LENGTH} 字符")

        # 检查 Redis 缓存
        cache_key = self._get_cache_key(text, voice, rate, volume)
        if redis_service.enabled:
            cached = redis_service.get(cache_key)
            if cached:
                app_logger.debug(f"TTS 缓存命中: {cache_key}")
                try:
                    return json.loads(cached)
                except (json.JSONDecodeError, TypeError):
                    pass

        # 根据引擎选择合成方式
        if settings.TTS_ENGINE == "edge-tts":
            result = await self._edge_tts(text, voice, rate, volume)
        elif settings.TTS_ENGINE == "cosyvoice":
            result = await self._cosyvoice(text, voice, rate, volume)
        else:
            result = {"audio_url": "", "duration": 0.0, "error": f"不支持的 TTS 引擎: {settings.TTS_ENGINE}"}

        # 写入 Redis 缓存
        if result.get("audio_url") and redis_service.enabled:
            redis_service.set(cache_key, json.dumps(result, ensure_ascii=False), ttl=settings.VOICE_CACHE_TTL)

        # 顺带清理磁盘过期语音文件（节流后的低频操作，移入线程池不阻塞事件循环）
        if result.get("audio_url"):
            await asyncio.to_thread(self._cleanup_expired_files)

        return result

    async def _edge_tts(self, text: str, voice: str, rate: str, volume: str) -> dict:
        """使用 Edge-TTS 合成语音"""
        try:
            import edge_tts

            # 生成唯一文件名
            file_hash = hashlib.md5(f"{text}|{voice}|{rate}|{volume}".encode()).hexdigest()[:16]
            filename = f"tts_{file_hash}.{settings.TTS_AUDIO_FORMAT}"
            output_path = self._storage_dir / filename

            # 如果文件已存在，直接返回
            if output_path.exists():
                audio_url = f"/voice_files/{filename}"
                return {"audio_url": audio_url, "duration": 0.0}

            communicate = edge_tts.Communicate(text, voice, rate=rate, volume=volume)
            await communicate.save(str(output_path))

            audio_url = f"/voice_files/{filename}"
            app_logger.info(f"✓ TTS 合成完成 (Edge-TTS): {filename}, 文本长度={len(text)}")
            return {"audio_url": audio_url, "duration": 0.0}

        except ImportError:
            app_logger.error("✗ edge-tts 未安装，请运行: uv add edge-tts")
            return {"audio_url": "", "duration": 0.0, "error": "edge-tts 未安装"}
        except Exception as e:
            app_logger.error(f"✗ Edge-TTS 合成失败: {e}", exc_info=True)
            return {"audio_url": "", "duration": 0.0, "error": str(e)}

    async def _cosyvoice(self, text: str, voice: str, rate: str, volume: str) -> dict:
        """使用 CosyVoice 合成语音（预留接口）"""
        # CosyVoice 2.0 部署较复杂，此处预留接口
        # 部署后可参考 CosyVoice 官方文档实现
        app_logger.warning("CosyVoice 引擎尚未实现，请使用 edge-tts 引擎")
        return {"audio_url": "", "duration": 0.0, "error": "CosyVoice 引擎尚未实现"}

    def health_check(self) -> dict:
        """健康检查"""
        # 统计存储目录中的音频文件数量
        file_count = 0
        total_size = 0
        if self._storage_dir and self._storage_dir.exists():
            for f in self._storage_dir.iterdir():
                if f.is_file():
                    file_count += 1
                    total_size += f.stat().st_size

        return {
            "status": "healthy" if settings.TTS_ENABLED else "disabled",
            "engine": settings.TTS_ENGINE,
            "voice": settings.TTS_DEFAULT_VOICE,
            "storage_files": file_count,
            "storage_size_mb": round(total_size / 1024 / 1024, 2),
        }


# 全局实例
tts_service = TTSService()
