/**
 * 对话 SSE 流式客户端。
 *
 * 后端为 POST + text/event-stream，浏览器 EventSource 不支持 POST，
 * 故用 fetch + ReadableStream 手动解析 SSE 帧。
 */
import { API_BASE } from './client'
import { clearAuth, getToken } from '../store/auth'
import type { PlanDetail, SseHandlers, StageEntry } from './types'

export interface StreamChatParams {
  message: string
  conversationId?: number | null
}

export interface PlanStreamHandlers {
  /** 每完成一个环节/一次尝试回调一次，可用于逐步渲染进度 */
  onStage?: (entry: StageEntry) => void
  /** 生成完成，返回新计划详情 */
  onDone?: (plan: PlanDetail) => void
  onError?: (message: string) => void
}

async function streamPlan(path: string, handlers: PlanStreamHandlers): Promise<void> {
  const token = getToken()
  const res = await fetch(`${API_BASE}${path}`, {
    method: 'POST',
    headers: {
      Accept: 'text/event-stream',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
  })

  if (res.status === 401) {
    clearAuth()
    handlers.onError?.('登录已失效，请重新登录')
    return
  }
  if (!res.ok || !res.body) {
    handlers.onError?.(`重新生成请求失败（HTTP ${res.status}）`)
    return
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''

  const handle = (chunk: string) => {
    const dataLines = chunk
      .split('\n')
      .filter((line) => line.startsWith('data:'))
      .map((line) => line.slice(5).trimStart())
    if (dataLines.length === 0) return

    let payload: { event?: string; data?: unknown }
    try {
      payload = JSON.parse(dataLines.join('\n'))
    } catch {
      return
    }

    if (payload.event === 'stage') {
      handlers.onStage?.(payload.data as StageEntry)
    } else if (payload.event === 'done') {
      handlers.onDone?.(payload.data as PlanDetail)
    } else if (payload.event === 'error') {
      handlers.onError?.((payload.data as { message: string }).message || '生成失败')
    }
  }

  try {
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      let idx: number
      while ((idx = buffer.indexOf('\n\n')) >= 0) {
        handle(buffer.slice(0, idx))
        buffer = buffer.slice(idx + 2)
      }
    }
    if (buffer.trim()) handle(buffer)
  } catch (err) {
    handlers.onError?.((err as Error).message || '流式读取中断')
  } finally {
    reader.releaseLock()
  }
}

/**
 * 首次生成健康管理计划并逐环节回调进度。
 * 后端事件序列：start → stage* → done / error。
 */
export async function streamGeneratePlan(handlers: PlanStreamHandlers): Promise<void> {
  return streamPlan('/api/plans/generate/stream', handlers)
}

/**
 * 重新生成健康管理计划并逐环节回调进度。
 * 后端事件序列：start → stage* → done / error。
 */
export async function streamRegeneratePlan(handlers: PlanStreamHandlers): Promise<void> {
  return streamPlan('/api/plans/regenerate', handlers)
}

/**
 * 发起对话并逐事件回调。返回最终 conversationId（可能来自 start 事件）。
 * 传入 signal 可中断流。
 */
export async function streamChat(
  params: StreamChatParams,
  handlers: SseHandlers,
  signal?: AbortSignal,
): Promise<void> {
  const token = getToken()
  const res = await fetch(`${API_BASE}/api/agent/chat`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({
      message: params.message,
      conversationId: params.conversationId ?? null,
    }),
    signal,
  })

  if (res.status === 401) {
    clearAuth()
    handlers.onError?.({ message: '登录已失效，请重新登录' })
    return
  }
  if (!res.ok || !res.body) {
    handlers.onError?.({ message: `对话请求失败（HTTP ${res.status}）` })
    return
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''

  try {
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })

      // SSE 以空行分隔事件块
      let idx: number
      while ((idx = buffer.indexOf('\n\n')) >= 0) {
        const chunk = buffer.slice(0, idx)
        buffer = buffer.slice(idx + 2)
        dispatch(chunk, handlers)
      }
    }
    // 处理未以空行结尾的残留块
    if (buffer.trim()) dispatch(buffer, handlers)
  } catch (err) {
    if ((err as Error).name !== 'AbortError') {
      handlers.onError?.({ message: (err as Error).message || '流式读取中断' })
    }
  } finally {
    reader.releaseLock()
  }
}

function dispatch(chunk: string, handlers: SseHandlers): void {
  const dataLines = chunk
    .split('\n')
    .filter((line) => line.startsWith('data:'))
    .map((line) => line.slice(5).trimStart())
  if (dataLines.length === 0) return

  let payload: { event?: string; data?: unknown }
  try {
    payload = JSON.parse(dataLines.join('\n'))
  } catch {
    return
  }

  const eventName = payload.event
  const data = payload.data as never
  switch (eventName) {
    case 'start':
      handlers.onStart?.(data)
      break
    case 'token':
      handlers.onToken?.(data)
      break
    case 'tool_call':
      handlers.onToolCall?.(data)
      break
    case 'tool_result':
      handlers.onToolResult?.(data)
      break
    case 'done':
      handlers.onDone?.(data)
      break
    case 'error':
      handlers.onError?.(data)
      break
    default:
      break
  }
}
