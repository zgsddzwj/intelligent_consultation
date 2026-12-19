import { create } from 'zustand'

export interface AuthUser {
  id: number
  username: string
  role: string
}

/** JWT Token 过期检查阈值（秒），提前 5 分钟判定即将过期 */
const TOKEN_EXPIRY_THRESHOLD = 5 * 60

export const AUTH_TOKEN_KEY = 'auth_token'
export const AUTH_USER_KEY = 'auth_user'
export const AUTH_SAVED_AT_KEY = 'auth_token_saved_at'

function decodeJwtPayload(token: string): Record<string, unknown> | null {
  try {
    const parts = token.split('.')
    if (parts.length !== 3) return null
    const b64 = parts[1].replace(/-/g, '+').replace(/_/g, '/')
    const padded = b64 + '='.repeat((4 - (b64.length % 4)) % 4)
    const json = decodeURIComponent(
      atob(padded)
        .split('')
        .map((c) => '%' + ('00' + c.charCodeAt(0).toString(16)).slice(-2))
        .join('')
    )
    return JSON.parse(json)
  } catch {
    return null
  }
}

export function isJwtExpired(token: string | null): boolean {
  if (!token) return true
  const payload = decodeJwtPayload(token)
  if (!payload) return true
  const exp = payload['exp'] as number | undefined
  if (!exp) return false
  return Math.floor(Date.now() / 1000) + TOKEN_EXPIRY_THRESHOLD >= exp
}

function readStoredUser(): AuthUser | null {
  const raw = localStorage.getItem(AUTH_USER_KEY)
  if (!raw) return null
  try {
    return JSON.parse(raw) as AuthUser
  } catch {
    localStorage.removeItem(AUTH_TOKEN_KEY)
    localStorage.removeItem(AUTH_USER_KEY)
    localStorage.removeItem(AUTH_SAVED_AT_KEY)
    return null
  }
}

interface AuthState {
  token: string | null
  user: AuthUser | null
  setAuth: (token: string, user?: AuthUser) => void
  clearAuth: () => void
  syncFromStorage: () => void
}

export const useAuthStore = create<AuthState>((set) => ({
  token: localStorage.getItem(AUTH_TOKEN_KEY),
  user: readStoredUser(),

  setAuth: (token, user) => {
    localStorage.setItem(AUTH_TOKEN_KEY, token)
    if (user) {
      localStorage.setItem(AUTH_USER_KEY, JSON.stringify(user))
    }
    localStorage.setItem(AUTH_SAVED_AT_KEY, String(Date.now()))
    set({ token, user: user ?? readStoredUser() })
  },

  clearAuth: () => {
    localStorage.removeItem(AUTH_TOKEN_KEY)
    localStorage.removeItem(AUTH_USER_KEY)
    localStorage.removeItem(AUTH_SAVED_AT_KEY)
    set({ token: null, user: null })
  },

  syncFromStorage: () => {
    set({
      token: localStorage.getItem(AUTH_TOKEN_KEY),
      user: readStoredUser(),
    })
  },
}))

// 全局同步：跨标签页 storage 事件与 auth:logout 事件
if (typeof window !== 'undefined') {
  window.addEventListener('storage', (e: StorageEvent) => {
    if (e.key === AUTH_TOKEN_KEY || e.key === AUTH_USER_KEY) {
      useAuthStore.getState().syncFromStorage()
    }
  })
  window.addEventListener('auth:logout', () => {
    useAuthStore.getState().clearAuth()
  })
}
