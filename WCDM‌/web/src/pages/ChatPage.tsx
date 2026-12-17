import { PaperClipOutlined, SendOutlined, StopOutlined } from '@ant-design/icons'
import { Button, Input, Space, Typography, Upload, message } from 'antd'
import { useEffect, useRef, useState } from 'react'

import { uploadAttachment } from '../api/endpoints'
import { streamChat } from '../api/sse'
import ChatMessageBubble, { type ChatMessage } from '../components/ChatMessageBubble'

let seq = 0
const uid = () => `m${Date.now()}-${++seq}`

export default function ChatPage() {
  const [messages, setMessages] = useState<ChatMessage[]>([])
  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const [conversationId, setConversationId] = useState<number | null>(null)
  const listRef = useRef<HTMLDivElement>(null)
  const abortRef = useRef<AbortController | null>(null)

  useEffect(() => {
    listRef.current?.scrollTo({ top: listRef.current.scrollHeight, behavior: 'smooth' })
  }, [messages])

  const push = (m: ChatMessage) => setMessages((prev) => [...prev, m])
  const patch = (id: string, fn: (m: ChatMessage) => ChatMessage) =>
    setMessages((prev) => prev.map((m) => (m.id === id ? fn(m) : m)))

  const send = async () => {
    const text = input.trim()
    if (!text || sending) return
    setInput('')
    setSending(true)
    push({ id: uid(), role: 'user', content: text })

    const assistantId = uid()
    push({ id: assistantId, role: 'assistant', content: '' })

    const controller = new AbortController()
    abortRef.current = controller
    try {
      await streamChat(
        { message: text, conversationId },
        {
          onStart: (d) => setConversationId(d.conversationId),
          onToken: (d) =>
            patch(assistantId, (m) => ({ ...m, content: m.content + d.content })),
          onToolCall: (d) =>
            push({ id: uid(), role: 'tool', tool: d.tool, args: d.args, content: '' }),
          onToolResult: (d) =>
            setMessages((prev) => {
              const idx = [...prev]
                .reverse()
                .findIndex((m) => m.role === 'tool' && m.tool === d.tool && m.result === undefined)
              if (idx < 0) return prev
              const realIdx = prev.length - 1 - idx
              const next = [...prev]
              next[realIdx] = { ...next[realIdx], result: d.result }
              return next
            }),
          onDone: (d) => {
            if (d.truncated) {
              push({
                id: uid(),
                role: 'error',
                content: '本轮达到最大推理步数/超时，回答可能不完整。可继续追问。',
              })
            }
          },
          onError: (d) => push({ id: uid(), role: 'error', content: d.message }),
        },
        controller.signal,
      )
    } finally {
      setSending(false)
      abortRef.current = null
      // 流结束若助手气泡仍为空，给出占位提示，避免空白气泡
      setMessages((prev) =>
        prev.map((m) =>
          m.id === assistantId && !m.content
            ? { ...m, content: '（本轮未返回文本内容，请重试或换个问法）' }
            : m,
        ),
      )
    }
  }

  return (
    <div className="chat-wrap">
      <div ref={listRef} className="chat-list">
        {messages.length === 0 && (
          <Typography.Paragraph type="secondary" style={{ textAlign: 'center', marginTop: 48 }}>
            你好，我是全病程健康管理助手。
            <br />
            可以试着问我：「我的健康管理计划是什么？」「这周我有哪些任务？」「帮我评估一下近期完成情况」
          </Typography.Paragraph>
        )}
        {messages.map((m) => (
          <ChatMessageBubble key={m.id} msg={m} />
        ))}
      </div>

      <div className="chat-composer">
        <Upload
          showUploadList={false}
          customRequest={async ({ file, onSuccess, onError }) => {
            try {
              const res = await uploadAttachment(
                file as unknown as File,
                conversationId ?? undefined,
              )
              onSuccess?.(res)
              message.success(
                res.ragReady ? `已上传并建立索引：${res.fileName}` : `已上传：${res.fileName}`,
              )
            } catch (err) {
              onError?.(err as Error)
              message.error((err as Error).message)
            }
          }}
        >
          <Button icon={<PaperClipOutlined />} title="上传附件（报告/图片/PDF）" />
        </Upload>

        <Input.TextArea
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="描述你的问题，或直接问「我的健康管理计划」… （Enter 发送 / Shift+Enter 换行）"
          autoSize={{ minRows: 2, maxRows: 5 }}
          onPressEnter={(e) => {
            if (!e.shiftKey) {
              e.preventDefault()
              void send()
            }
          }}
        />

        <Space direction="vertical">
          <Button
            type="primary"
            icon={<SendOutlined />}
            loading={sending}
            onClick={() => void send()}
            disabled={!input.trim()}
          >
            发送
          </Button>
          {sending && (
            <Button icon={<StopOutlined />} onClick={() => abortRef.current?.abort()}>
              停止
            </Button>
          )}
        </Space>
      </div>

      <div className="compliance-note">本内容仅供参考，不能替代专业医疗诊断</div>
    </div>
  )
}
