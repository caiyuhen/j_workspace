/**
 * 对话 SSE 流式客户端。
 *
 * 小程序无 EventSource，使用 wx.request 的 enableChunked 分块回调；
 * 按字节定位 "\n\n"（[10,10]）切分事件帧，逐帧 UTF-8 解码，避免多字节字符被切断。
 * 若基础库不支持分块，则回退为整包返回后一次性解析。
 */
const { baseUrl } = require('./request')

const NL = 10

function utf8Decode(bytes) {
  let out = ''
  let i = 0
  while (i < bytes.length) {
    const b = bytes[i]
    if (b < 0x80) {
      out += String.fromCharCode(b)
      i += 1
    } else if (b >= 0xc0 && b < 0xe0) {
      out += String.fromCharCode(((b & 0x1f) << 6) | (bytes[i + 1] & 0x3f))
      i += 2
    } else if (b >= 0xe0 && b < 0xf0) {
      out += String.fromCharCode(
        ((b & 0x0f) << 12) | ((bytes[i + 1] & 0x3f) << 6) | (bytes[i + 2] & 0x3f),
      )
      i += 3
    } else {
      const cp =
        ((b & 0x07) << 18) |
        ((bytes[i + 1] & 0x3f) << 12) |
        ((bytes[i + 2] & 0x3f) << 6) |
        (bytes[i + 3] & 0x3f)
      const u = cp - 0x10000
      out += String.fromCharCode(0xd800 + (u >> 10), 0xdc00 + (u & 0x3ff))
      i += 4
    }
  }
  return out
}

function toBytes(data) {
  if (!data) return []
  if (data instanceof ArrayBuffer) return Array.from(new Uint8Array(data))
  if (typeof data === 'string') {
    // 兜底：字符串按 UTF-8 手工编码
    const bytes = []
    for (let i = 0; i < data.length; i += 1) {
      let c = data.charCodeAt(i)
      if (c < 0x80) bytes.push(c)
      else if (c < 0x800) bytes.push(0xc0 | (c >> 6), 0x80 | (c & 0x3f))
      else {
        if (c >= 0xd800 && c <= 0xdbff) {
          const c2 = data.charCodeAt(i + 1)
          c = 0x10000 + ((c - 0xd800) << 10) + (c2 - 0xdc00)
          i += 1
        }
        bytes.push(
          0xe0 | (c >> 12),
          0x80 | ((c >> 6) & 0x3f),
          0x80 | (c & 0x3f),
        )
      }
    }
    return bytes
  }
  return []
}

function findFrameEnd(bytes) {
  for (let i = 0; i + 1 < bytes.length; i += 1) {
    if (bytes[i] === NL && bytes[i + 1] === NL) return i
  }
  return -1
}

function dispatch(rawFrame, handlers) {
  const lines = rawFrame.split('\n')
  const dataLines = []
  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i]
    if (line.indexOf('data:') === 0) dataLines.push(line.slice(5).replace(/^\s/, ''))
  }
  if (!dataLines.length) return

  let payload
  try {
    payload = JSON.parse(dataLines.join('\n'))
  } catch (e) {
    return
  }

  const d = payload.data || {}
  switch (payload.event) {
    case 'start':
      handlers.onStart && handlers.onStart(d)
      break
    case 'token':
      handlers.onToken && handlers.onToken(d)
      break
    case 'tool_call':
      handlers.onToolCall && handlers.onToolCall(d)
      break
    case 'tool_result':
      handlers.onToolResult && handlers.onToolResult(d)
      break
    case 'done':
      handlers.onDone && handlers.onDone(d)
      break
    case 'error':
      handlers.onError && handlers.onError(d)
      break
    default:
      break
  }
}

function streamChat(params, handlers) {
  const token = getApp().globalData.token
  let pending = []

  const consume = (bytes) => {
    pending = pending.concat(bytes)
    let idx = findFrameEnd(pending)
    while (idx >= 0) {
      const frame = pending.slice(0, idx)
      pending = pending.slice(idx + 2)
      dispatch(utf8Decode(frame), handlers)
      idx = findFrameEnd(pending)
    }
  }

  const task = wx.request({
    url: baseUrl() + '/api/agent/chat',
    method: 'POST',
    data: {
      message: params.message,
      conversationId: params.conversationId || null,
    },
    header: Object.assign(
      { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
      token ? { Authorization: 'Bearer ' + token } : {},
    ),
    responseType: 'arraybuffer',
    enableChunked: true,
    success(res) {
      // 基础库不支持分块时，整包返回后一次性解析
      if (typeof task.onChunkReceived !== 'function' && res.data) {
        consume(toBytes(res.data))
      }
    },
    fail(err) {
      handlers.onError && handlers.onError({ message: (err && err.errMsg) || '对话请求失败' })
    },
  })

  if (typeof task.onChunkReceived === 'function') {
    task.onChunkReceived((res) => consume(toBytes(res.data)))
  }

  return task
}

module.exports = { streamChat }
