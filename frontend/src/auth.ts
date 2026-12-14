import { createClient } from '@supabase/supabase-js'
import { apiOrigin } from './config'

const projectUrl = import.meta.env.VITE_SUPABASE_URL
const publishableKey = import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY
const options = { persistSession: false, detectSessionInUrl: false }

export const auth = projectUrl && publishableKey
  ? createClient(projectUrl, publishableKey, { auth: { ...options, storageKey: 'secure-database-web' } }).auth
  : null

export function recoveryClient() {
  return createClient(projectUrl, publishableKey, {
    auth: { ...options, storageKey: 'secure-database-recovery', autoRefreshToken: false }
  }).auth
}

export function explainError(error: unknown, fallback: string) {
  const { code, status } = (error ?? {}) as { code?: string; status?: number }
  if (status === 429 || code?.includes('rate_limit')) return 'Too many attempts. Wait before trying again.'
  const messages: Record<string, string> = {
    invalid_credentials: 'The email or password is incorrect.',
    email_not_confirmed: 'Verify your email before signing in.',
    otp_expired: 'That code is invalid or expired. Request a new code.',
    weak_password: 'Choose a stronger password.',
    same_password: 'Choose a password that differs from your current password.',
    signup_disabled: 'New accounts are currently unavailable.'
  }
  return (code && messages[code]) || fallback
}

export class SessionEnded extends Error {}

export interface Connection {
  connected: true
  host: string
  port: number
  database_name: string
  username: string
  ssl_mode: 'require' | 'verify-full'
}

export async function connectionRequest(method: 'GET' | 'PUT' | 'DELETE', signal?: AbortSignal, body?: object) {
  const session = await auth?.getSession()
  if (session?.error || !session?.data.session) throw new SessionEnded()
  const headers = new Headers({ Authorization: `Bearer ${session.data.session.access_token}` })
  if (body) headers.set('Content-Type', 'application/json')
  const response = await fetch(`${apiOrigin}/api/connection`, {
    method, headers, credentials: 'omit', redirect: 'error', referrerPolicy: 'no-referrer',
    cache: 'no-store', signal, body: body ? JSON.stringify(body) : undefined
  })
  if (response.status === 401) throw new SessionEnded()
  if (!response.ok) throw new Error('Connection request failed')
  return await response.json() as Connection | { connected: false }
}
