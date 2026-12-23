import { useState, useRef, useEffect, useCallback } from 'react'
import { Input, Button, message, Upload, Tag, Tooltip, Badge, Typography, Space } from 'antd'
import {
  SendOutlined,
  StopOutlined,
  MedicineBoxOutlined,
  HeartOutlined,
  BulbOutlined,
  SafetyCertificateOutlined,
  FileImageOutlined,
  DeleteOutlined,
  LoadingOutlined,
} from '@ant-design/icons'
import { ChatMessage, TypingIndicator, WelcomeScreen } from '../components/chat'
import VoiceInput from '../components/voice/VoiceInput'
import { consultationApi } from '../services/consultation'
import { useConsultationStore } from '../stores/consultation'
import { createCancellableRequest } from '../services/api'
import { imageAnalysisApi } from '../services/imageAnalysis'
import { useAuthStore } from '../stores/auth'
import { getErrorMessage } from '../utils/errors'
import type { ChatRequest } from '../types/chat'

const { TextArea } = Input
const { Text } = Typography

const MAX_INPUT_LENGTH = 5000
const INPUT_WARNING_THRESHOLD = 4500

// 快捷问题建议
const quickSuggestions = [
  { icon: <HeartOutlined />, text: '头痛怎么办', color: '#dc2626' },
  { icon: <BulbOutlined />, text: '感冒用药建议', color: '#d97706' },
  { icon: <MedicineBoxOutlined />, text: '血压正常范围', color: '#16a34a' },
  { icon: <SafetyCertificateOutlined />, text: '体检报告解读', color: '#2563eb' },
]

export default function PatientPortal() {
  const messages = useConsultationStore((state) => state.messages)
  const consultationId = useConsultationStore((state) => state.consultationId)
  const addMessage = useConsultationStore((state) => state.addMessage)
  const updateLastMessage = useConsultationStore((state) => state.updateLastMessage)
  const setConsultationId = useConsultationStore((state) => state.setConsultationId)
  const clearMessages = useConsultationStore((state) => state.clearMessages)

  const messagesEndRef = useRef<HTMLDivElement>(null)
  const scrollContainerRef = useRef<HTMLDivElement>(null)
  // 用户是否停留在底部附近：仅此时才自动跟随滚动，
  // 否则流式期间的每个chunk都会把用户拽回底部，无法回看上文
  const isNearBottomRef = useRef(true)
  const contentRef = useRef<string>('')  // 用 ref 累加流式内容，避免闭包陈旧值
  const thinkingStepsRef = useRef<Array<{ content: string; ts: number }>>([])  // 累加 thinking 步骤
  const [isStreaming, setIsStreaming] = useState(false)
  const [hasFirstToken, setHasFirstToken] = useState(false)
  const [isUploading, setIsUploading] = useState(false)
  const streamCancelRef = useRef<(() => void) | null>(null)
  const streamGenRef = useRef(0)

  const resetStreamState = useCallback(() => {
    streamGenRef.current += 1
    streamCancelRef.current?.()
    streamCancelRef.current = null
    setIsStreaming(false)
    setHasFirstToken(false)
    contentRef.current = ''
    thinkingStepsRef.current = []
  }, [])

  // 组件卸载时中断进行中的流式请求，防止残留回调污染新会话
  useEffect(() => {
    return () => {
      resetStreamState()
    }
  }, [resetStreamState])
  const [input, setInput] = useState('')
  const [isComposing, setIsComposing] = useState(false) // 中文输入法组合状态

  // 字数状态派生
  const inputLength = input.length
  const isOverWarning = inputLength > INPUT_WARNING_THRESHOLD
  const isOverLimit = inputLength > MAX_INPUT_LENGTH

  // 监听滚动位置，维护"是否接近底部"标记（120px阈值）
  useEffect(() => {
    const el = scrollContainerRef.current
    if (!el) return
    const onScroll = () => {
      const distance = el.scrollHeight - el.scrollTop - el.clientHeight
      isNearBottomRef.current = distance < 120
    }
    el.addEventListener('scroll', onScroll, { passive: true })
    return () => el.removeEventListener('scroll', onScroll)
  }, [])

  // 自动滚动到底部：仅当用户本就在底部附近时跟随；
  // 流式期间用 instant 滚动避免高频smooth动画排队掉帧，结束时再用smooth过渡
  useEffect(() => {
    if (!isNearBottomRef.current) return
    messagesEndRef.current?.scrollIntoView({
      behavior: isStreaming ? 'auto' : 'smooth',
    })
  }, [messages, isStreaming, hasFirstToken])

  const buildChatRequest = useCallback((msg: string): ChatRequest => {
    const authUser = useAuthStore.getState().user
    return {
      message: msg,
      consultation_id: consultationId || undefined,
      user_id: authUser?.id,
    }
  }, [consultationId])

  const handleStreamChat = useCallback(async (msg: string) => {
    setIsStreaming(true)
    setHasFirstToken(false)
    contentRef.current = ''
    thinkingStepsRef.current = []

    // 添加一个占位的 assistant 消息
    addMessage({ role: 'assistant', content: '', isStreaming: true, isThinking: true })

    const currentGen = ++streamGenRef.current
    const isStale = () => currentGen !== streamGenRef.current

    const cancellable = createCancellableRequest()
    streamCancelRef.current = cancellable.cancel

    try {
      await consultationApi.chatStream(
        buildChatRequest(msg),
        {
          onStart: (cid) => {
            if (isStale()) return
            if (cid) setConsultationId(cid)
          },
          onThinking: (content) => {
            if (isStale()) return
            thinkingStepsRef.current = [...thinkingStepsRef.current, { content, ts: Date.now() }]
            updateLastMessage({
              thinkingSteps: thinkingStepsRef.current,
              isThinking: true,
            })
          },
          onFirstToken: () => {
            if (isStale()) return
            updateLastMessage({ isThinking: false })
            setHasFirstToken(true)
          },
          onMessage: (chunk) => {
            if (isStale()) return
            contentRef.current += chunk
            updateLastMessage({ content: contentRef.current, isStreaming: true })
          },
          onSources: (sources) => {
            if (isStale()) return
            updateLastMessage({ sources })
          },
          onDone: (cid) => {
            if (isStale()) return
            if (cid) setConsultationId(cid)
            updateLastMessage({ isStreaming: false, isThinking: false })
            setIsStreaming(false)
            setHasFirstToken(false)
            contentRef.current = ''
            thinkingStepsRef.current = []
          },
          onError: (error) => {
            if (isStale()) return
            message.error('发送失败: ' + error)
            updateLastMessage({ content: '抱歉，处理您的咨询时遇到问题，请重试。', isStreaming: false, isThinking: false })
            setIsStreaming(false)
            setHasFirstToken(false)
            contentRef.current = ''
            thinkingStepsRef.current = []
          },
        },
        { signal: cancellable.signal }
      )
    } finally {
      if (!isStale()) {
        streamCancelRef.current = null
      }
    }
  }, [addMessage, updateLastMessage, setConsultationId, buildChatRequest])

  const handleSend = useCallback(() => {
    if (!input.trim() || isStreaming || isComposing) return
    if (input.length > MAX_INPUT_LENGTH) {
      message.warning(`消息内容过长，请控制在 ${MAX_INPUT_LENGTH} 字符以内`)
      return
    }

    const userMessage = input.trim()
    addMessage({ role: 'user', content: userMessage })
    setInput('')

    handleStreamChat(userMessage)
  }, [input, isStreaming, isComposing, addMessage, handleStreamChat])

  /** 语音识别完成后直接发送消息 */
  const handleVoiceSend = useCallback((text: string) => {
    if (!text.trim() || isStreaming) return
    if (text.length > MAX_INPUT_LENGTH) {
      message.warning(`语音识别内容过长，请控制在 ${MAX_INPUT_LENGTH} 字符以内`)
      return
    }
    const userMessage = text.trim()
    addMessage({ role: 'user', content: userMessage })
    setInput('')
    handleStreamChat(userMessage)
  }, [isStreaming, addMessage, handleStreamChat])

  const handleQuickSuggestion = useCallback((text: string) => {
    if (isStreaming) return
    addMessage({ role: 'user', content: text })
    handleStreamChat(text)
  }, [isStreaming, addMessage, handleStreamChat])

  const handleStopStream = useCallback(() => {
    resetStreamState()
    updateLastMessage({ isStreaming: false, isThinking: false })
  }, [resetStreamState, updateLastMessage])

  const handleImageUpload = async (file: File) => {
    if (isUploading) return false
    // 图片类型校验（后端支持 JPG/PNG/GIF/WebP/BMP）
    const ALLOWED_IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/gif', 'image/webp', 'image/bmp']
    if (!ALLOWED_IMAGE_TYPES.includes(file.type)) {
      message.error('不支持的图片格式，请上传 JPG/PNG/GIF/WebP/BMP 格式的图片')
      return false
    }
    // 图片大小校验（后端限制5MB）
    if (file.size > 5 * 1024 * 1024) {
      message.error('图片大小超过限制（最大 5MB）')
      return false
    }

    setIsUploading(true)
    try {
      const response = await imageAnalysisApi.analyze(file)
      const terms = response.medical_terms
      let formattedTerms = ''
      if (Array.isArray(terms) && terms.length > 0) {
        formattedTerms = terms
          .map((item) => {
            if (typeof item === 'string') return item
            if (item && typeof item === 'object' && 'term' in item && item.term) {
              return item.type ? `${item.term}（${item.type}）` : item.term
            }
            return ''
          })
          .filter(Boolean)
          .join('、')
      } else if (terms && typeof terms === 'object') {
        formattedTerms = Object.entries(terms)
          .filter(([, vals]) => Array.isArray(vals) && vals.length > 0)
          .map(([k, vals]) => `- ${k}：${vals.join('、')}`)
          .join('\n')
      }

      // 优先展示自然语言解读 extracted_text，兜底 analysis_result / analysis
      const analysisBody = (typeof response.extracted_text === 'string' && response.extracted_text.trim())
        ? response.extracted_text.trim()
        : (typeof response.analysis_result === 'string' && response.analysis_result.trim())
          ? response.analysis_result.trim()
          : (typeof response.analysis === 'string' && response.analysis.trim() ? response.analysis.trim() : '已完成图片分析')
      const analysisText = formattedTerms
        ? `图片分析结果：\n${analysisBody}\n\n提取的医疗术语：\n${formattedTerms}`
        : `图片分析结果：\n${analysisBody}`

      addMessage({ role: 'user', content: `[图片] ${file.name}` })
      addMessage({ role: 'assistant', content: analysisText })

      message.success('图片分析完成')
    } catch (error: unknown) {
      message.error('图片分析失败: ' + getErrorMessage(error, '未知错误'))
    } finally {
      setIsUploading(false)
    }
    return false
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100%', overflow: 'hidden' }}>
      {/* 页面标题栏 */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          padding: '16px 32px',
          background: 'var(--background-white)',
          borderBottom: '1px solid var(--border-color)',
          flexShrink: 0,
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
          <div
            style={{
              width: '40px',
              height: '40px',
              borderRadius: '12px',
              background: 'linear-gradient(135deg, #2563eb 0%, #0d9488 100%)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
            }}
          >
            <MedicineBoxOutlined style={{ fontSize: '20px', color: '#fff' }} />
          </div>
          <div>
            <Text strong style={{ fontSize: '16px' }}>患者咨询门户</Text>
            <br />
            <Text type="secondary" style={{ fontSize: '12px' }}>AI 驱动的智能问诊助手</Text>
          </div>
        </div>

        <Space size="middle">
          <Badge status="success" />
          <Tag color="blue" style={{ margin: 0 }}>在线服务中</Tag>
          {messages.length > 0 && (
            <Tooltip title="清空对话">
              <Button
                type="text"
                icon={<DeleteOutlined />}
                aria-label="清空对话"
                onClick={() => {
                  resetStreamState()
                  clearMessages()
                  message.success('对话已清空')
                }}
                size="small"
              />
            </Tooltip>
          )}
        </Space>
      </div>

      {/* 聊天容器 */}
        <div
          style={{
            flex: 1,
            minHeight: 0,
            display: 'flex',
            flexDirection: 'column',
            overflow: 'hidden',
            maxWidth: '960px',
            width: '100%',
            margin: '0 auto',
          }}
>
        {/* 消息列表 */}
        <div
          ref={scrollContainerRef}
          style={{
            flex: 1,
            overflowY: 'auto',
            padding: '16px 0',
          }}
        >
          {messages.length === 0 ? (
            <WelcomeScreen
              quickSuggestions={quickSuggestions}
              onQuickSuggestion={handleQuickSuggestion}
            />
          ) : (
            <>
              {messages.map((item, index) => (
                <ChatMessage
                  key={item.id || index}
                  message={item}
                  index={index}
                />
              ))}
              {/* 流式输出中但还没有内容且没有 thinking 时显示打字指示器 */}
              {isStreaming && !hasFirstToken &&
                !(messages.length > 0 && messages[messages.length - 1].thinkingSteps?.length) &&
                <TypingIndicator />}
            </>
          )}
          <div ref={messagesEndRef} />
        </div>

        {/* 输入区域 */}
        <div
          style={{
            padding: '16px 24px 20px',
            background: 'var(--background-white)',
            borderTop: '1px solid var(--border-color)',
            flexShrink: 0,
          }}
        >
          <div style={{ display: 'flex', gap: '12px', alignItems: 'flex-end' }}>
            <div style={{ flex: 1 }}>
              <TextArea
                value={input}
                onChange={(e) => {
                  const val = e.target.value
                  // 软限制：超限时截断但不打断输入法
                  if (!isComposing && val.length > MAX_INPUT_LENGTH) {
                    setInput(val.slice(0, MAX_INPUT_LENGTH))
                  } else {
                    setInput(val)
                  }
                }}
                onCompositionStart={() => setIsComposing(true)}
                onCompositionEnd={(e) => {
                  setIsComposing(false)
                  // 组合结束时检查长度
                  const val = (e.target as HTMLTextAreaElement).value
                  if (val.length > MAX_INPUT_LENGTH) {
                    setInput(val.slice(0, MAX_INPUT_LENGTH))
                  }
                }}
                onPressEnter={(e) => {
                  if (!e.shiftKey && !isComposing) {
                    e.preventDefault()
                    handleSend()
                  }
                }}
                placeholder="描述您的症状或健康问题，AI 将为您提供专业建议..."
                rows={2}
                disabled={isStreaming}
                maxLength={MAX_INPUT_LENGTH}
                showCount={false}
                style={{
                  borderRadius: '12px',
                  fontSize: '14px',
                  resize: 'none',
                  transition: 'all 0.25s ease',
                }}
                onFocus={(e) => {
                  e.target.style.borderColor = 'var(--primary-color)'
                  e.target.style.boxShadow = '0 0 0 3px rgba(37, 99, 235, 0.08)'
                }}
                onBlur={(e) => {
                  e.target.style.borderColor = 'var(--border-color-strong)'
                  e.target.style.boxShadow = 'none'
                }}
              />
            </div>

            <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
              {/* 语音输入 */}
              <VoiceInput
                onTranscript={(text) => setInput(text)}
                onSend={handleVoiceSend}
                disabled={isStreaming}
                variant="circle"
              />

              <Tooltip title={isUploading ? '正在分析图片...' : '上传图片进行医疗识别'}>
                <Upload
                  beforeUpload={handleImageUpload}
                  showUploadList={false}
                  accept="image/*"
                  disabled={isUploading || isStreaming}
                >
                  <Button
                    icon={isUploading ? <LoadingOutlined /> : <FileImageOutlined />}
                    shape="circle"
                    size="large"
                    aria-label="上传医疗图片"
                    disabled={isUploading || isStreaming}
                    style={{
                      width: '44px',
                      height: '44px',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                      borderColor: 'var(--primary-200)',
                      color: 'var(--primary-color)',
                      background: 'var(--primary-50)',
                    }}
                  />
                </Upload>
              </Tooltip>

              {isStreaming ? (
                <Tooltip title="停止生成">
                  <Button
                    danger
                    type="primary"
                    shape="circle"
                    size="large"
                    aria-label="停止生成"
                    icon={<StopOutlined />}
                    onClick={handleStopStream}
                    style={{
                      width: '44px',
                      height: '44px',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                    }}
                  />
                </Tooltip>
              ) : (
                <Tooltip title="发送消息 (Enter)">
                  <Button
                    type="primary"
                    shape="circle"
                    size="large"
                    aria-label="发送消息"
                    icon={<SendOutlined />}
                    onClick={handleSend}
                    disabled={!input.trim()}
                    style={{
                      width: '44px',
                      height: '44px',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'center',
                    }}
                  />
                </Tooltip>
              )}
            </div>
          </div>

          <div
            style={{
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
              marginTop: '6px',
              padding: '0 4px',
            }}
          >
            <Text type="secondary" style={{ fontSize: '11px' }}>
              Enter 发送 · Shift+Enter 换行
            </Text>
            {inputLength > 0 && (
              <Text style={{ fontSize: '11px', color: isOverLimit ? '#ff4d4f' : isOverWarning ? '#faad14' : 'var(--primary-color)', fontWeight: 600 }}>
                {inputLength} / {MAX_INPUT_LENGTH} 字符{isOverWarning && !isOverLimit && ' · 即将达到上限'}{isOverLimit && ' · 已超出'}
              </Text>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
