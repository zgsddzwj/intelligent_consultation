import { useEffect } from 'react'
import { Navigate, useLocation } from 'react-router-dom'
import { message } from 'antd'
import { useAuthStore, isJwtExpired } from '../stores/auth'
import { ROLE_LABELS } from '../utils/errors'

interface AuthGuardProps {
  children: React.ReactNode
  requireAuth?: boolean
  allowedRoles?: string[]
}

/**
 * 路由守卫：未登录或角色不符时跳转（状态来源于集中式 useAuthStore，无渲染期副作用）
 */
export default function AuthGuard({
  children,
  requireAuth = false,
  allowedRoles,
}: AuthGuardProps) {
  const location = useLocation()
  const token = useAuthStore((s) => s.token)
  const user = useAuthStore((s) => s.user)
  const clearAuth = useAuthStore((s) => s.clearAuth)

  const expired = !!token && isJwtExpired(token)
  const needsAuth = requireAuth || Boolean(allowedRoles && allowedRoles.length > 0)

  // 过期清理放到 effect，避免渲染期触发 state 更新
  useEffect(() => {
    if (expired) {
      clearAuth()
    }
  }, [expired, clearAuth])

  if (needsAuth && (!token || expired)) {
    return <Navigate to="/login" state={{ from: location.pathname }} replace />
  }

  if (allowedRoles && allowedRoles.length > 0) {
    if (!user || !allowedRoles.includes(user.role)) {
      return <RoleDeniedRedirect allowedRoles={allowedRoles} />
    }
  }

  return <>{children}</>
}

/** 角色不符时弹出提示并跳转首页 */
function RoleDeniedRedirect({ allowedRoles }: { allowedRoles: string[] }) {
  useEffect(() => {
    const labels = allowedRoles.map((r) => ROLE_LABELS[r] || r).join('、')
    message.warning(`该页面需要${labels}权限，当前账号无权访问`)
  }, [allowedRoles])

  return <Navigate to="/" replace />
}
