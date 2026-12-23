import { API_BASE_URL, post, get } from './api'
import { clearAuthToken } from './auth'
import { useAuthStore } from '../stores/auth'
import type {
  ChatRequest,
  SourceRef,
  ChatResponse,
  ChatStreamEvent,
  ConsultationHistoryItem,
  ConsultationDetail,
} from '../types/chat'

// 统一复用 types/chat 中的共享类型，避免重复维护两套相同结构
export type {
  ChatRequest,
  SourceRef,
  ChatResponse,
  ChatStreamEvent,
  ConsultationHistoryItem,
  ConsultationDetail,
}

/**
 * 流式聊天回调
 */
export interface ChatStreamCallbacks {
  /** 开始对话 */
  onStart?: (consultationId?: number) => void
  /** 思考过程 */
  onThinking?: (content: string) => void
  /** 首个token到达 */
  onFirstToken?: () => void
  /** 消息片段 */
  onMessage?: (chunk: string) => void
  /** 信息来源 */
  onSources?: (sources: SourceRef[]) => void
  /** 对话完成 */
  onDone?: (consultationId?: number) => void
  /** 发生错误 */
  onError?: (error: string) => void
}

/**
 * 流式聊天选项
 */
export interface ChatStreamOptions {
  /** AbortSignal 用于取消请求 */
  signal?: AbortSignal
}

/**
 * 咨询历史分页响应（与后端 PaginatedResponse 对齐）
 */
export interface PaginatedConsultationHistory {
  items: ConsultationHistoryItem[]
  total: number
  page: number
  page_size: number
  total_pages: number
}

/**
 * 反馈请求
 */
export interface FeedbackRequest {
  consultation_id: number
  trace_id?: string
  rating: number
  comment?: string
  helpful?: boolean
}

/**
 * 咨询API服务 - 增强版
 *
 * 封装所有与医疗咨询相关的API调用：
 * - 智能对话聊天
 * - 流式对话
 * - 历史记录查询
 * - 会话详情获取
 * - 用户反馈
 */
export const consultationApi = {
  /**
   * 发送消息进行AI对话
   */
  chat: (data: ChatRequest) =>
    post<ChatResponse>('/consultation/chat', data),

  /**
   * 流式对话（SSE POST，支持 thinking）
   * 使用 fetch + ReadableStream 解析 SSE，支持 POST body
   * 支持 AbortController 取消请求；读流空闲超过 90s 视为连接挂起自动中断
   */
  chatStream: async (
    data: ChatRequest,
    callbacks: ChatStreamCallbacks,
    options?: ChatStreamOptions
  ): Promise<void> => {
    const token = useAuthStore.getState().token
    // 与 Axios 统一复用 API_BASE_URL（支持 VITE_API_BASE_URL 覆盖）
    const url = `${API_BASE_URL}/consultation/chat/stream`

    // 内部控制器：既响应调用方的 signal，也支持空闲超时自动中断
    const controller = new AbortController()
    const onExternalAbort = () => controller.abort()
    if (options?.signal) {
      if (options.signal.aborted) return
      options.signal.addEventListener('abort', onExternalAbort)
    }

    const IDLE_TIMEOUT_MS = 90_000

    try {
      const response = await fetch(url, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify(data),
        signal: controller.signal,
      })

      if (!response.ok) {
        // 401：令牌失效，清理本地状态并广播登出（与 axios 拦截器行为一致）
        if (response.status === 401) {
          clearAuthToken()
          window.dispatchEvent(new CustomEvent('auth:logout', { detail: { reason: 'token_expired' } }))
          callbacks.onError?.('登录已过期，请重新登录')
          return
        }
        callbacks.onError?.(
          response.status === 429 ? '请求过于频繁，请稍后再试' : `服务异常（${response.status}），请稍后重试`
        )
        return
      }

      const reader = response.body?.getReader()
      if (!reader) {
        callbacks.onError?.('无法读取响应流')
        return
      }

      const decoder = new TextDecoder()
      let buffer = ''

      /** 读一块数据，带空闲超时；返回 null 表示超时中断 */
      const readWithTimeout = async (): Promise<ReadableStreamReadResult<Uint8Array> | null> => {
        let timer: ReturnType<typeof setTimeout> | undefined
        try {
          return await Promise.race([
            reader.read(),
            new Promise<null>((resolve) => {
              timer = setTimeout(() => resolve(null), IDLE_TIMEOUT_MS)
            }),
          ])
        } finally {
          if (timer) clearTimeout(timer)
        }
      }

      const dispatchEventBlock = (rawEvent: string): boolean => {
        const dataLines = rawEvent
          .split(/\r?\n/)
          .filter((l) => l.startsWith('data:'))
          .map((l) => l.slice(5).replace(/^ /, ''))
        if (dataLines.length === 0) return false

        try {
          const event = JSON.parse(dataLines.join('\n')) as ChatStreamEvent

          switch (event.type) {
            case 'start':
              callbacks.onStart?.(event.consultation_id)
              break
            case 'thinking':
              callbacks.onThinking?.(event.content || '')
              break
            case 'first_token':
              callbacks.onFirstToken?.()
              break
            case 'message':
              callbacks.onMessage?.(event.content || '')
              break
            case 'sources':
              callbacks.onSources?.(event.sources || [])
              break
            case 'done':
              callbacks.onDone?.(event.consultation_id)
              return true
            case 'error':
              callbacks.onError?.(event.error || '未知错误')
              return true
          }
        } catch (e) {
          console.warn('SSE事件解析失败:', e)
        }
        return false
      }

      // reading 标志控制循环退出；done/error 事件通过 return 直接结束整个函数
      let reading = true
      let terminalEmitted = false
      while (reading) {
        const result = await readWithTimeout()
        if (result === null) {
          controller.abort()
          callbacks.onError?.('响应超时，请稍后重试')
          return
        }
        const { done, value } = result
        if (done) {
          // 流正常结束时冲洗 decoder 与尾部缓冲，避免丢失最后一条无空行结尾的 SSE 事件
          buffer += decoder.decode()
          if (buffer.trim()) {
            terminalEmitted = dispatchEventBlock(buffer) || terminalEmitted
          }
          reading = false
          continue
        }

        buffer += decoder.decode(value, { stream: true })

        // SSE 事件以空行分隔（兼容 CRLF）；单个事件内多行 data: 需拼接
        const events = buffer.split(/\r?\n\r?\n/)
        buffer = events.pop() || ''

        for (const rawEvent of events) {
          if (dispatchEventBlock(rawEvent)) {
            terminalEmitted = true
            return
          }
        }
      }

      // 若服务端未发送显式 done/error 事件便关闭连接，兜底调用 onDone 防止输入框永久锁定
      if (!terminalEmitted && !controller.signal.aborted) {
        callbacks.onDone?.()
      }
    } catch (error) {
      // AbortError 不触发 onError（属于正常取消）
      if (error instanceof DOMException && error.name === 'AbortError') {
        return
      }
      callbacks.onError?.(error instanceof Error ? error.message : '网络错误')
    } finally {
      if (options?.signal) {
        options.signal.removeEventListener('abort', onExternalAbort)
      }
    }
  },

  /**
   * 获取咨询历史记录列表（分页参数与后端 /consultation/history 对齐）
   */
  getHistory: (userId?: number, pageSize = 10, page = 1) =>
    get<PaginatedConsultationHistory>('/consultation/history', {
      params: { user_id: userId, page, page_size: pageSize },
    }),

  /**
   * 获取单个会话详情
   */
  getDetail: (id: number) =>
    get<ConsultationDetail>(`/consultation/${id}`),

  /**
   * 结束当前会话
   */
  endSession: (consultationId: number) =>
    post<unknown>(`/consultation/${consultationId}/end`),

  /**
   * 提交用户反馈
   */
  submitFeedback: (data: FeedbackRequest) =>
    post<unknown>('/consultation/feedback', data),
}
