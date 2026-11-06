import { Collapse, Tag } from 'antd'

export type ChatRole = 'user' | 'assistant' | 'tool' | 'error'

export interface ChatMessage {
  id: string
  role: ChatRole
  content: string
  tool?: string
  args?: unknown
  result?: unknown
}

export default function ChatMessageBubble({ msg }: { msg: ChatMessage }) {
  const rowClass = msg.role === 'user' ? 'chat-row user' : 'chat-row'

  if (msg.role === 'tool') {
    return (
      <div className={rowClass}>
        <Collapse
          size="small"
          style={{ maxWidth: '76%', background: '#fffbe6', borderColor: '#ffe58f' }}
          items={[
            {
              key: '1',
              label: (
                <span>
                  <Tag color="gold">工具调用</Tag>
                  {msg.tool}
                </span>
              ),
              children: (
                <div className="mono">
                  {msg.args != null && (
                    <>
                      <div>参数：{JSON.stringify(msg.args, null, 2)}</div>
                    </>
                  )}
                  {msg.result != null && (
                    <div style={{ marginTop: 8 }}>
                      结果：{JSON.stringify(msg.result, null, 2).slice(0, 1500)}
                    </div>
                  )}
                </div>
              ),
            },
          ]}
        />
      </div>
    )
  }

  const cls =
    msg.role === 'user'
      ? 'chat-bubble user'
      : msg.role === 'error'
        ? 'chat-bubble error'
        : 'chat-bubble assistant'

  return (
    <div className={rowClass}>
      <div className={cls}>{msg.content}</div>
    </div>
  )
}
