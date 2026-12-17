/** 统一请求封装：JWT 注入 + 响应包络解包 + 401 清理登录态。 */
import { clearAuth, getToken } from '../store/auth'
import type { Envelope } from './types'

export const API_BASE = import.meta.env.VITE_API_BASE || ''

export class ApiError extends Error {
  code: number
  constructor(code: number, message: string) {
    super(message)
    this.code = code
    this.name = 'ApiError'
  }
}

function authHeaders(): Record<string, string> {
  const token = getToken()
  return token ? { Authorization: `Bearer ${token}` } : {}
}

async function unwrap<T>(res: Response): Promise<T> {
  if (res.status === 401) {
    clearAuth()
    throw new ApiError(401, '登录已失效，请重新登录')
  }
  let body: Envelope<T> & { detail?: string }
  try {
    body = (await res.json()) as Envelope<T> & { detail?: string }
  } catch {
    throw new ApiError(res.status, `请求失败（HTTP ${res.status}）`)
  }
  if (typeof body.code !== 'number') {
    if (!res.ok) {
      throw new ApiError(res.status, body.detail || `请求失败（HTTP ${res.status}）`)
    }
    return body as T
  }
  if (body.code !== 0) {
    throw new ApiError(body.code, body.message || '业务处理失败')
  }
  return body.data
}

export async function request<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      ...authHeaders(),
      ...(options.body && !(options.body instanceof FormData)
        ? { 'Content-Type': 'application/json' }
        : {}),
      ...(options.headers as Record<string, string> | undefined),
    },
  })
  return unwrap<T>(res)
}

export function get<T>(path: string): Promise<T> {
  return request<T>(path)
}

export function post<T>(path: string, body?: unknown): Promise<T> {
  return request<T>(path, {
    method: 'POST',
    body: body === undefined ? undefined : JSON.stringify(body),
  })
}

export function postForm<T>(path: string, form: FormData): Promise<T> {
  return request<T>(path, { method: 'POST', body: form })
}
