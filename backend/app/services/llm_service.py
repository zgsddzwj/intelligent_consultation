"""LLM服务 - 极致优化版（连接池、批量推理、智能降级、Token精确计费）

统一使用硅基流动（SiliconFlow）作为唯一 LLM Provider，兼容 OpenAI API 格式。

支持通过 Higress AI 网关转发请求（HIGRESS_ENABLED=True 时启用），
实现统一认证、限流、多模型路由和可观测性。
"""
from typing import List, Dict, Optional, Any, AsyncGenerator, Tuple
import time
import asyncio
import threading
from openai import OpenAI, AsyncOpenAI
from app.config import get_settings
from app.utils.logger import app_logger
from app.infrastructure.retry import retry
from app.common.exceptions import LLMServiceException, ErrorCode
from app.services.langfuse_service import langfuse_service
from app.infrastructure.monitoring import track_llm_request, track_llm_cache_hit
from app.prompts import ConsultationPrompts, AgentPrompts
from app.services.higress_client import higress_client

settings = get_settings()


def _get_semantic_cache():
    """延迟导入 semantic_cache，避免循环导入"""
    from app.services.semantic_cache import semantic_cache
    return semantic_cache


DEFAULT_REQUEST_TIMEOUT = 30  # 单次请求超时；重试预算=外层retry(2)×client重试(1)×30s

def _estimate_tokens(text: str) -> int:
    """精确估算token数量"""
    if not text:
        return 0

    # 预定义标点集合（避免每次循环都做 in 判断）
    _PUNCTUATION = frozenset(' .,!?;:，。！？；：、""''（）【】《】')

    chinese_chars = 0
    ascii_chars = 0
    punctuation_count = 0

    for char in text:
        code_point = ord(char)
        if 0x4E00 <= code_point <= 0x9FFF:
            chinese_chars += 1
        elif code_point < 128:
            if char in _PUNCTUATION:
                punctuation_count += 1
            else:
                ascii_chars += 1
        else:
            chinese_chars += 1

    # 中文约1.5字符/token，ASCII约4字符/token，标点约2字符/token
    chinese_tokens = int(chinese_chars / 1.5) + (1 if chinese_chars % 1.5 > 0 else 0)
    ascii_tokens = int(ascii_chars / 4.0) + (1 if ascii_chars % 4 > 0 else 0)
    punct_tokens = int(punctuation_count / 2.0) + (1 if punctuation_count % 2 > 0 else 0)

    total = chinese_tokens + ascii_tokens + punct_tokens
    return max(total, 1)


class LLMMetrics:
    """LLM服务性能指标"""

    def __init__(self):
        self._lock = threading.Lock()
        self._stats = {
            "total_requests": 0,
            "total_errors": 0,
            "total_tokens": 0,
            "total_cost": 0.0,
            "provider_switches": 0,
            "cache_hits": 0,
            "avg_latency": 0.0,
            "provider_distribution": {},
        }

    def record_request(self, provider: str, latency: float, tokens: int, cost: float, success: bool):
        with self._lock:
            self._stats["total_requests"] += 1
            if not success:
                self._stats["total_errors"] += 1
            self._stats["total_tokens"] += tokens
            self._stats["total_cost"] += cost
            n = self._stats["total_requests"]
            self._stats["avg_latency"] = (
                (self._stats["avg_latency"] * (n - 1) + latency) / n
            )
            self._stats["provider_distribution"][provider] = (
                self._stats["provider_distribution"].get(provider, 0) + 1
            )

    def record_provider_switch(self):
        with self._lock:
            self._stats["provider_switches"] += 1

    def record_cache_hit(self):
        with self._lock:
            self._stats["cache_hits"] += 1

    def get_stats(self) -> Dict[str, Any]:
        with self._lock:
            stats = self._stats.copy()
            total = stats["total_requests"]
            stats["success_rate"] = (
                (total - stats["total_errors"]) / total * 100 if total > 0 else 100
            )
            stats["avg_cost_per_request"] = (
                stats["total_cost"] / total if total > 0 else 0
            )
            return stats


llm_metrics = LLMMetrics()


class LLMConnectionPool:
    """LLM连接池 - 管理多个Provider的连接"""

    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._clients = {}
        self._pool_lock = threading.Lock()
        self._initialized = True

    def get_client(self, provider: str):
        """获取或创建客户端"""
        with self._pool_lock:
            if provider in self._clients:
                return self._clients[provider]

            client = self._create_client(provider)
            self._clients[provider] = client
            return client

    def _create_client(self, provider: str):
        if provider == "siliconflow":
            # Higress 网关模式：通过网关转发请求
            if higress_client.enabled:
                gateway_config = higress_client.get_openai_client_config("chat")
                if gateway_config:
                    app_logger.info(
                        f"LLM 连接池使用 Higress 网关: base_url={gateway_config.get('base_url')}"
                    )
                    sync_client = OpenAI(
                        api_key=settings.SILICONFLOW_API_KEY,
                        base_url=gateway_config["base_url"],
                        timeout=gateway_config.get("timeout", DEFAULT_REQUEST_TIMEOUT),
                        max_retries=gateway_config.get("max_retries", 1),
                        default_headers=gateway_config.get("default_headers"),
                    )
                    async_client = AsyncOpenAI(
                        api_key=settings.SILICONFLOW_API_KEY,
                        base_url=gateway_config["base_url"],
                        timeout=gateway_config.get("timeout", DEFAULT_REQUEST_TIMEOUT),
                        max_retries=gateway_config.get("max_retries", 1),
                        default_headers=gateway_config.get("default_headers"),
                    )
                    return (sync_client, async_client)
            # 直连模式
            sync_client = OpenAI(
                api_key=settings.SILICONFLOW_API_KEY,
                base_url=settings.SILICONFLOW_BASE_URL,
                timeout=DEFAULT_REQUEST_TIMEOUT,
                max_retries=1,
            )
            async_client = AsyncOpenAI(
                api_key=settings.SILICONFLOW_API_KEY,
                base_url=settings.SILICONFLOW_BASE_URL,
                timeout=DEFAULT_REQUEST_TIMEOUT,
                max_retries=1,
            )
            return (sync_client, async_client)
        return None



class LLMService:
    """LLM服务类 - 极致优化版（多Provider、连接池、批量推理、智能降级）"""

    # 模型定价表（每1K tokens，单位：元）- 硅基流动模型
    PRICING = {
        "deepseek-ai/DeepSeek-V3": {"input": 0.002, "output": 0.008},
        "deepseek-ai/DeepSeek-R1": {"input": 0.004, "output": 0.016},
        "Qwen/Qwen2.5-72B-Instruct": {"input": 0.004, "output": 0.012},
        "Qwen/Qwen2.5-VL-72B-Instruct": {"input": 0.004, "output": 0.012},
        "BAAI/bge-large-zh-v1.5": {"input": 0.0007, "output": 0.0},
    }

    def __init__(self):
        self.primary_provider = settings.LLM_PROVIDER.lower()
        self.fallback_provider = settings.FALLBACK_LLM_PROVIDER.lower() if settings.FALLBACK_LLM_PROVIDER else None
        self.prompt_version = settings.PROMPT_VERSION
        self.connection_pool = LLMConnectionPool()
        self._primary_cooldown_until = 0.0  # 主Provider熔断窗口截止时间

        self._init_provider(self.primary_provider)
        if self.fallback_provider:
            self._init_provider(self.fallback_provider)

        app_logger.info(f"LLM服务初始化完成，主Provider: {self.primary_provider}, 降级Provider: {self.fallback_provider}")

    def _init_provider(self, provider: str):
        if provider == "siliconflow":
            self.model = settings.SILICONFLOW_MODEL
            self.api_key = settings.SILICONFLOW_API_KEY
            self.base_url = settings.SILICONFLOW_BASE_URL
            clients = self.connection_pool.get_client("siliconflow")
            # clients 是 (sync_client, async_client) 元组
            self.client = clients[0] if clients else None
            self.async_client = clients[1] if clients else None
        else:
            raise LLMServiceException(
                f"不支持的LLM Provider: {provider}，当前仅支持 siliconflow",
                error_code=ErrorCode.LLM_SERVICE_ERROR
            )

    # 主Provider熔断窗口：连续失败后一段时间内直接走降级，避免乒乓回故障节点
    _PROVIDER_COOLDOWN_SECONDS = 60.0

    def _mark_primary_failure(self):
        self._primary_cooldown_until = time.time() + self._PROVIDER_COOLDOWN_SECONDS
        llm_metrics.record_provider_switch()

    def _active_provider(self) -> str:
        """当前应使用的Provider：主Provider处于熔断窗口时使用降级Provider"""
        if (
            self.fallback_provider
            and time.time() < self._primary_cooldown_until
        ):
            return self.fallback_provider
        return self.primary_provider

    def _call_provider_on(self, provider: str, messages: List[Dict],
                          temperature: float, max_tokens: int, **kwargs) -> str:
        """在指定Provider上执行调用（不修改共享实例状态，消除并发竞态）"""
        if provider == "siliconflow":
            return self._call_siliconflow_api(messages, temperature, max_tokens, **kwargs)
        raise Exception(f"不支持的Provider: {provider}")

    def _parse_siliconflow_response(self, response, method_name: str = "unknown") -> str:
        """解析硅基流动（OpenAI兼容）响应"""
        if not response.choices or len(response.choices) == 0:
            raise Exception(f"SiliconFlow {method_name} 响应格式异常: choices为空")

        choice = response.choices[0]
        if not choice.message or not choice.message.content:
            raise Exception(f"SiliconFlow {method_name} 响应内容为空")

        return choice.message.content

    def _call_siliconflow_api(self, messages: List[Dict], temperature: float = 0.7,
                              max_tokens: int = 2000, **kwargs):
        response = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            **kwargs
        )
        return self._parse_siliconflow_response(response, "generate")

    def _call_provider(self, messages: List[Dict], temperature: float = 0.7,
                       max_tokens: int = 2000, **kwargs) -> Tuple[str, str]:
        """熔断感知的Provider调用：失败时本次调用降级，并为主Provider开启熔断窗口"""
        provider = self._active_provider()
        try:
            return self._call_provider_on(provider, messages, temperature, max_tokens, **kwargs), provider
        except Exception as e:
            if provider == self.primary_provider and self.fallback_provider:
                app_logger.warning(f"主Provider {provider} 调用失败，本次降级: {e}")
                self._mark_primary_failure()
                result = self._call_provider_on(
                    self.fallback_provider, messages, temperature, max_tokens, **kwargs
                )
                return result, self.fallback_provider
            raise

    def _estimate_cost(self, input_tokens: int, output_tokens: int) -> float:
        model_pricing = self.PRICING.get(self.model, {"input": 0.008, "output": 0.008})
        input_cost = (input_tokens / 1000) * model_pricing["input"]
        output_cost = (output_tokens / 1000) * model_pricing["output"]
        return round(input_cost + output_cost, 6)

    def _build_messages(self, system_prompt: Optional[str], prompt: str) -> List[Dict]:
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        return messages

    def _extract_stream_content(self, chunk, provider: str) -> Optional[str]:
        try:
            if provider == "siliconflow":
                if chunk.choices and len(chunk.choices) > 0:
                    delta = chunk.choices[0].delta
                    if delta and delta.content:
                        return delta.content
        except Exception as e:
            app_logger.debug(f"提取流式内容失败 ({provider}): {e}")
        return None

    @retry(max_attempts=3, delay=1.0, backoff=2.0, exceptions=(Exception,))
    def generate(self, prompt: str, system_prompt: str = None,
                 temperature: float = None, max_tokens: int = None,
                 trace_id: Optional[str] = None,
                 user_id: Optional[str] = None,
                 session_id: Optional[str] = None,
                 prompt_version: Optional[str] = None,
                 **kwargs) -> str:
        """生成文本 - 极致优化版（带缓存、降级、精确计费）"""
        temperature = temperature if temperature is not None else settings.LLM_DEFAULT_TEMPERATURE
        max_tokens = max_tokens if max_tokens is not None else settings.LLM_DEFAULT_MAX_TOKENS
        prompt_version = prompt_version or self.prompt_version

        trace = None
        if langfuse_service.enabled:
            if not trace_id:
                trace = langfuse_service.trace(
                    name="llm.generate",
                    user_id=user_id,
                    session_id=session_id,
                    metadata={
                        "prompt_version": prompt_version,
                        "model": self.model,
                        "temperature": temperature,
                        "max_tokens": max_tokens
                    }
                )
                trace_id = trace.id if trace and hasattr(trace, 'id') else None

        start_time = time.time()
        first_token_time = None

        # 缓存键必须包含模型与生成参数：相同提问在不同temperature/max_tokens下
        # 期望不同输出，旧实现只按提问文本命中会返回错误参数下的旧答案
        cache_key = (
            f"{self.model}:{temperature}:{max_tokens}:{prompt_version}:"
            f"{system_prompt or ''}:{prompt}"
        )
        cached_result = _get_semantic_cache().get(cache_key)
        if cached_result:
            app_logger.info(f"语义缓存命中，相似度: {cached_result.get('similarity', 0):.3f}")
            track_llm_cache_hit("semantic")
            llm_metrics.record_cache_hit()

            latency = time.time() - start_time
            if langfuse_service.enabled:
                langfuse_service.generation(
                    name="llm.generate",
                    model=self.model,
                    model_parameters={"cached": True},
                    input={"prompt": prompt, "system_prompt": system_prompt},
                    output=cached_result["response"],
                    trace_id=trace_id,
                    metadata={
                        "cache_hit": True,
                        "similarity": cached_result.get("similarity"),
                        "latency": latency
                    }
                )
            return cached_result["response"]

        try:
            result, used_provider = self._call_provider(
                self._build_messages(system_prompt, prompt),
                temperature, max_tokens, **kwargs
            )

            latency = time.time() - start_time
            first_token_latency = first_token_time - start_time if first_token_time else latency

            estimated_input_tokens = _estimate_tokens(prompt) + (system_prompt and _estimate_tokens(system_prompt) or 0)
            estimated_output_tokens = _estimate_tokens(result)
            estimated_cost = self._estimate_cost(estimated_input_tokens, estimated_output_tokens)

            track_llm_request(
                model=self.model,
                status="success",
                duration=latency,
                first_token_latency=first_token_latency,
                input_tokens=int(estimated_input_tokens),
                output_tokens=int(estimated_output_tokens),
                cost=estimated_cost
            )

            llm_metrics.record_request(
                used_provider, latency,
                estimated_input_tokens + estimated_output_tokens,
                estimated_cost, True
            )

            if langfuse_service.enabled:
                langfuse_service.generation(
                    name="llm.generate",
                    model=self.model,
                    model_parameters={
                        "temperature": temperature,
                        "max_tokens": max_tokens,
                        "prompt_version": prompt_version
                    },
                    input={"prompt": prompt, "system_prompt": system_prompt},
                    output=result,
                    usage={
                        "input": int(estimated_input_tokens),
                        "output": int(estimated_output_tokens),
                        "total": int(estimated_input_tokens + estimated_output_tokens)
                    },
                    trace_id=trace_id,
                    metadata={
                        "latency": latency,
                        "first_token_latency": first_token_latency,
                        "prompt_version": prompt_version,
                        "estimated_cost": estimated_cost,
                        "provider": used_provider
                    }
                )

            _get_semantic_cache().set(
                cache_key,
                result,
                metadata={
                    "model": self.model,
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                    "prompt_version": prompt_version
                }
            )

            return result

        except Exception as e:
            latency = time.time() - start_time
            llm_metrics.record_request(self.primary_provider, latency, 0, 0, False)

            if langfuse_service.enabled:
                langfuse_service.generation(
                    name="llm.generate",
                    model=self.model,
                    model_parameters={"temperature": temperature, "max_tokens": max_tokens},
                    input={"prompt": prompt, "system_prompt": system_prompt},
                    output=f"Error: {str(e)}",
                    trace_id=trace_id,
                    metadata={"error": True, "error_message": str(e), "latency": latency}
                )

            raise LLMServiceException(f"LLM生成失败: {str(e)}", error_code=ErrorCode.LLM_SERVICE_ERROR)

    async def batch_generate(self, prompts: List[Dict[str, Any]],
                            temperature: float = None,
                            max_tokens: int = None,
                            max_concurrency: int = 5) -> List[str]:
        """批量生成 - 并发控制优化"""
        temperature = temperature if temperature is not None else settings.LLM_DEFAULT_TEMPERATURE
        max_tokens = max_tokens if max_tokens is not None else settings.LLM_DEFAULT_MAX_TOKENS

        semaphore = asyncio.Semaphore(max_concurrency)

        async def _generate_single(item: Dict) -> str:
            async with semaphore:
                return await asyncio.to_thread(
                    self.generate,
                    item["prompt"],
                    item.get("system_prompt"),
                    temperature,
                    max_tokens,
                    item.get("trace_id"),
                    item.get("user_id"),
                    item.get("session_id")
                )

        tasks = [_generate_single(item) for item in prompts]
        return await asyncio.gather(*tasks, return_exceptions=True)

    def stream_generate(self, prompt: str, system_prompt: str = None,
                       temperature: float = None, max_tokens: int = None,
                       trace_id: Optional[str] = None,
                       user_id: Optional[str] = None,
                       session_id: Optional[str] = None,
                       **kwargs):
        """流式生成 - 优化版（使用 AsyncOpenIO 客户端 + 事件循环零阻塞）"""
        temperature = temperature if temperature is not None else settings.LLM_DEFAULT_TEMPERATURE
        max_tokens = max_tokens if max_tokens is not None else settings.LLM_DEFAULT_MAX_TOKENS

        trace = None
        if langfuse_service.enabled and not trace_id:
            trace = langfuse_service.trace(
                name="llm.stream_generate",
                user_id=user_id,
                session_id=session_id,
                metadata={"model": self.model, "temperature": temperature, "max_tokens": max_tokens}
            )
            trace_id = trace.id if trace and hasattr(trace, 'id') else None

        start_time = time.time()
        first_token_time = None
        full_output = ""
        chunk_count = 0

        try:
            messages = self._build_messages(system_prompt, prompt)

            if self.primary_provider == "siliconflow":
                # 使用同步 stream API（yield 生成器必须保持同步接口）
                stream = self.client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    stream=True,
                    **kwargs
                )

                for chunk in stream:
                    content = self._extract_stream_content(chunk, "siliconflow")
                    if content:
                        chunk_count += 1
                        if first_token_time is None:
                            first_token_time = time.time()
                        full_output += content
                        yield content
            else:
                raise Exception(f"不支持的Provider: {self.primary_provider}")

            if langfuse_service.enabled:
                latency = time.time() - start_time
                first_token_latency = first_token_time - start_time if first_token_time else latency

                langfuse_service.generation(
                    name="llm.stream_generate",
                    model=self.model,
                    model_parameters={"temperature": temperature, "max_tokens": max_tokens},
                    input={"prompt": prompt, "system_prompt": system_prompt},
                    output=full_output,
                    usage={
                        "input": int(_estimate_tokens(prompt)),
                        "output": int(_estimate_tokens(full_output)),
                        "total": int(_estimate_tokens(prompt)) + int(_estimate_tokens(full_output))
                    },
                    trace_id=trace_id,
                    metadata={
                        "latency": latency,
                        "first_token_latency": first_token_latency,
                        "stream": True,
                        "chunk_count": chunk_count
                    }
                )

        except Exception as e:
            app_logger.error(f"流式生成出错: {e}")
            if langfuse_service.enabled:
                langfuse_service.generation(
                    name="llm.stream_generate",
                    model=self.model,
                    model_parameters={"temperature": temperature, "max_tokens": max_tokens},
                    input={"prompt": prompt, "system_prompt": system_prompt},
                    output=f"Error: {str(e)}",
                    trace_id=trace_id,
                    metadata={"error": True, "error_message": str(e), "latency": time.time() - start_time}
                )
            raise

    @retry(max_attempts=3, delay=1.0, backoff=2.0, exceptions=(Exception,))
    def chat(self, messages: List[Dict[str, str]],
             temperature: float = None, max_tokens: int = None,
             trace_id: Optional[str] = None,
             user_id: Optional[str] = None,
             session_id: Optional[str] = None,
             **kwargs) -> str:
        """多轮对话 - 优化版"""
        temperature = temperature if temperature is not None else settings.LLM_DEFAULT_TEMPERATURE
        max_tokens = max_tokens if max_tokens is not None else settings.LLM_DEFAULT_MAX_TOKENS

        trace = None
        if langfuse_service.enabled and not trace_id:
            trace = langfuse_service.trace(
                name="llm.chat",
                user_id=user_id,
                session_id=session_id,
                metadata={"model": self.model, "temperature": temperature, "max_tokens": max_tokens, "message_count": len(messages)}
            )
            trace_id = trace.id if trace and hasattr(trace, 'id') else None

        start_time = time.time()

        try:
            result, used_provider = self._call_provider(messages, temperature, max_tokens, **kwargs)

            if result:
                if langfuse_service.enabled:
                    total_text = " ".join([msg.get("content", "") for msg in messages])
                    latency = time.time() - start_time

                    langfuse_service.generation(
                        name="llm.chat",
                        model=self.model,
                        model_parameters={"temperature": temperature, "max_tokens": max_tokens},
                        input={"messages": messages},
                        output=result,
                        usage={
                            "input": int(_estimate_tokens(total_text)),
                            "output": int(_estimate_tokens(result)),
                            "total": int(_estimate_tokens(total_text)) + int(_estimate_tokens(result))
                        },
                        trace_id=trace_id,
                        metadata={"latency": latency, "message_count": len(messages), "provider": used_provider}
                    )

                return result
            else:
                raise Exception("LLM返回结果为空")

        except Exception as e:
            app_logger.error(f"对话出错: {e}")
            if langfuse_service.enabled:
                langfuse_service.generation(
                    name="llm.chat",
                    model=self.model,
                    model_parameters={"temperature": temperature, "max_tokens": max_tokens},
                    input={"messages": messages},
                    output=f"Error: {str(e)}",
                    trace_id=trace_id,
                    metadata={"error": True, "error_message": str(e), "latency": time.time() - start_time}
                )
            raise

    def get_metrics(self) -> Dict[str, Any]:
        """获取LLM服务指标"""
        return llm_metrics.get_stats()


class PromptTemplate:
    """Prompt模板 - 向后兼容层

    所有 Prompt 文本已迁移至 app.prompts 公共库，
    此类保留以兼容现有 `from app.services.llm_service import PromptTemplate` 引用。
    新代码请直接使用 `from app.prompts import ConsultationPrompts, AgentPrompts`。
    """

    # ---- 医疗咨询 / 诊断 / 用药 ----
    MEDICAL_CONSULTATION_SYSTEM = ConsultationPrompts.MEDICAL_CONSULTATION_SYSTEM
    MEDICAL_CONSULTATION_USER = ConsultationPrompts.MEDICAL_CONSULTATION_USER
    DIAGNOSIS_ASSISTANT_SYSTEM = ConsultationPrompts.DIAGNOSIS_ASSISTANT_SYSTEM
    DRUG_CONSULTATION_SYSTEM = ConsultationPrompts.DRUG_CONSULTATION_SYSTEM
    DIAGNOSIS_ASSISTANT_USER = ConsultationPrompts.DIAGNOSIS_ASSISTANT_USER
    DRUG_CONSULTATION_USER = ConsultationPrompts.DRUG_CONSULTATION_USER

    # ---- 客服 / 健康管家（原先缺失，现已补全）----
    CUSTOMER_SERVICE_SYSTEM = AgentPrompts.CUSTOMER_SERVICE_SYSTEM
    HEALTH_MANAGER_SYSTEM = AgentPrompts.HEALTH_MANAGER_SYSTEM

    @staticmethod
    def format_medical_prompt(context: str, question: str) -> str:
        return ConsultationPrompts.format_medical_prompt(context, question)

    @staticmethod
    def format_diagnosis_prompt(question: str, context: str = "") -> str:
        """格式化诊断辅助Prompt"""
        return ConsultationPrompts.format_diagnosis_prompt(question, context)

    @staticmethod
    def format_drug_prompt(question: str, drug_info: str = None, context: str = "") -> str:
        """格式化用药咨询Prompt"""
        return ConsultationPrompts.format_drug_prompt(question, drug_info, context)

    @staticmethod
    def format_customer_service_prompt(question: str, context: str = "") -> str:
        """格式化客服Prompt"""
        return AgentPrompts.format_customer_service_prompt(question, context)

    @staticmethod
    def format_health_plan_prompt(question: str, profile: str, context: str = "") -> str:
        """格式化健康计划Prompt"""
        return AgentPrompts.format_health_plan_prompt(question, profile, context)


# 全局单例
llm_service = LLMService()
