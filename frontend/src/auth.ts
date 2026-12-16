import axios, { type InternalAxiosRequestConfig } from 'axios'
import { apiOrigin } from './config'

export interface Session {
  user: { id: string; email: string }
  expires_at: number
}

export interface Connection {
  connected: true
  host: string
  port: number
  database_name: string
  username: string
  ssl_mode: 'require' | 'verify-full' | 'disable'
}

type ApiErrorBody = { detail?: { code?: string; expires_at?: number } }
type RetryConfig = InternalAxiosRequestConfig & { retriedAfterRefresh?: boolean }
type ConsentDetails = { redirect_url: string } |
  { client_name: string; scope: string; redirect_uri: string }

export class SessionEnded extends Error {}

const api = axios.create({
  baseURL: apiOrigin,
  withCredentials: true,
  timeout: 20_000
})

function errorDetail(error: unknown) {
  return axios.isAxiosError<ApiErrorBody>(error) ? error.response?.data?.detail : undefined
}

export function isInvalidConsent(error: unknown) {
  return axios.isAxiosError(error) && [400, 404, 410, 422].includes(error.response?.status ?? 0)
}

let refreshing: Promise<Session> | undefined

export function refreshSession(rejectedExpiry?: number) {
  refreshing ??= api.post<Session>('/api/auth/refresh', { rejected_expiry: rejectedExpiry })
    .then(response => response.data)
    .finally(() => { refreshing = undefined })
  return refreshing
}

api.interceptors.response.use(response => response, async (error: unknown) => {
  const detail = errorDetail(error)
  if (detail?.code === 'session_ended') throw new SessionEnded()
  if (axios.isAxiosError(error) && error.response?.status === 401 && detail?.code === 'session_expired') {
    const config = error.config as RetryConfig | undefined
    if (!config || config.retriedAfterRefresh || config.url === '/api/auth/refresh') {
      throw new SessionEnded()
    }
    config.retriedAfterRefresh = true
    await refreshSession(detail.expires_at)
    return api.request(config)
  }
  throw error
})

export const auth = {
  async session() {
    try {
      return (await api.get<Session>('/api/auth/session')).data
    } catch (error) {
      if (error instanceof SessionEnded) return null
      throw error
    }
  },
  async login(email: string, password: string) {
    return (await api.post<Session>('/api/auth/login', { email, password })).data
  },
  async signup(email: string, password: string) {
    await api.post('/api/auth/signup', { email, password })
  },
  async sendCode(email: string, purpose: 'signup' | 'recovery') {
    await api.post(purpose === 'signup' ? '/api/auth/resend' : '/api/auth/recover', { email })
  },
  async verify(email: string, token: string, purpose: 'signup' | 'recovery') {
    const { data } = await api.post<Session | { recovery: true }>('/api/auth/verify', { email, token, purpose })
    return data
  },
  async resetPassword(password: string) {
    await api.post('/api/auth/recovery/password', { password })
  },
  async logout() {
    await api.post('/api/auth/logout')
  },
  async consent(authorizationId: string) {
    return (await api.get<ConsentDetails>('/api/auth/consent/' + encodeURIComponent(authorizationId))).data
  },
  async decide(authorizationId: string, approve: boolean) {
    const path = '/api/auth/consent/' + encodeURIComponent(authorizationId)
    return (await api.post<{ redirect_url: string }>(path, { action: approve ? 'approve' : 'deny' })).data
  }
}

export function errorCode(error: unknown) {
  return errorDetail(error)?.code
}

export function explainError(error: unknown, fallback: string) {
  const code = errorCode(error)
  if (code?.includes('rate_limit')) return 'Too many attempts. Wait before trying again.'
  const messages: Record<string, string> = {
    invalid_credentials: 'The email or password is incorrect.',
    email_not_confirmed: 'Verify your email before signing in.',
    otp_expired: 'That code is invalid or expired. Request a new code and try again.',
    weak_password: 'Choose a stronger password.',
    same_password: 'Choose a password that differs from your current password.',
    signup_disabled: 'New accounts are currently unavailable.',
    verification_unavailable: 'Email verification is unavailable. Contact the site administrator.'
  }
  return (code && messages[code]) || fallback
}

export async function connectionRequest(method: 'GET' | 'PUT' | 'DELETE', signal?: AbortSignal, body?: object) {
  return (await api.request<Connection | { connected: false; requires_reconnect?: boolean }>({
    url: '/api/connection', method, signal, data: body
  })).data
}
