import { post } from './api'
import { useAuthStore, isJwtExpired, type AuthUser } from '../stores/auth'

export interface LoginRequest {
  username: string
  password: string
}

export interface LoginResponse {
  access_token: string
  token_type: string
  user_id: number
  username: string
  role: string
}

export interface RegisterRequest {
  username: string
  email: string
  password: string
  role?: string
}

export const authApi = {
  login: (data: LoginRequest) => post<LoginResponse>('/users/login', data),
  register: (data: RegisterRequest) => post<unknown>('/users/register', data),
}

export function saveAuthToken(token: string, user?: AuthUser) {
  useAuthStore.getState().setAuth(token, user)
}

export function clearAuthToken() {
  useAuthStore.getState().clearAuth()
}

export function getAuthUser(): AuthUser | null {
  return useAuthStore.getState().user
}

export function isTokenExpired(): boolean {
  return isJwtExpired(useAuthStore.getState().token)
}

/** 纯查询函数：不在渲染期派发事件或修改 state */
export function isAuthenticated(): boolean {
  const token = useAuthStore.getState().token
  return !!token && !isJwtExpired(token)
}
