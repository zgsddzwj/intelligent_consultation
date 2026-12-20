import type { SourceRef } from '../types/chat'

/** 匹配内联来源标注，如 [来源：xxx] / [来源:xxx] / [来源N：xxx] */
function matchInlineSources(content: string): { cleaned: string; sources: SourceRef[] } {
  const sources: SourceRef[] = []
  const seen = new Set<string>()
  const re = /\[来源\s*\d*\s*[：:]\s*([^\]]+?)\]/g

  const cleaned = content.replace(re, (_match, title: string) => {
    const t = title.trim()
    if (t && !seen.has(t)) {
      seen.add(t)
      sources.push({ title: t })
    }
    return ''
  })

  return { cleaned, sources }
}

/** 匹配独立的免责声明段（以"免责声明"或"本回答仅供参考"开头） */
function matchDisclaimer(content: string): { cleaned: string; disclaimer: string | null } {
  const re = /(?:\n+|^)\s*(?:【?免责声明】?[\s\S]*$|本回答仅供参考[\s\S]*$)$/
  const dMatch = content.match(re)
  if (dMatch) {
    return {
      cleaned: content.slice(0, dMatch.index).trim(),
      disclaimer: dMatch[0].trim(),
    }
  }
  return { cleaned: content, disclaimer: null }
}

/** 从 AI 回复文本中提取内联来源标注和免责声明，返回清洗后的正文 */
export function extractSourcesAndClean(content: string): {
  body: string
  inlineSources: SourceRef[]
  disclaimer: string | null
} {
  const { cleaned: s1, sources: inlineSources } = matchInlineSources(content)
  const cleaned = s1.replace(/[ \t]+\n/g, '\n').replace(/  +/g, ' ')
  const { cleaned: finalBody, disclaimer } = matchDisclaimer(cleaned)
  return { body: finalBody.trim(), inlineSources, disclaimer }
}

/** 仅允许 http/https 协议的外链地址，阻断 javascript:/data: 等伪协议 */
export function safeExternalUrl(rawUrl?: string): string | null {
  if (!rawUrl) return null
  try {
    const origin = typeof window !== 'undefined' ? window.location.origin : 'https://localhost'
    const parsed = new URL(rawUrl, origin)
    return parsed.protocol === 'http:' || parsed.protocol === 'https:' ? parsed.href : null
  } catch {
    return null
  }
}
