import { ApiError } from '../services/api'

/** 角色展示标签映射（全应用唯一来源） */
export const ROLE_LABELS: Record<string, string> = {
  admin: '管理员',
  doctor: '医生',
  patient: '患者',
}

/** 统一从未知异常提取面向用户的中文错误提示 */
export function getErrorMessage(err: unknown, fallback = '操作失败，请稍后重试'): string {
  if (err instanceof ApiError) {
    return err.message || fallback
  }
  if (err instanceof Error) {
    return err.message || fallback
  }
  if (typeof err === 'string' && err.trim()) {
    return err
  }
  return fallback
}
