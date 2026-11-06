import { BulbOutlined, CheckOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert,
  Button,
  Card,
  Col,
  Input,
  List,
  Row,
  Space,
  Tag,
  Typography,
  message,
} from 'antd'
import { useState } from 'react'

import { activatePrompt, fetchPrompts, optimizePrompt } from '../api/endpoints'
import type { PromptRow } from '../api/types'

const SCENE_LABEL: Record<string, string> = {
  agent_system: '对话系统提示词',
  plan_gen: '计划生成',
  task_gen: '任务生成',
  evaluate: '七维评估',
  chat: '健康问答',
  doc_qa: '文档问答',
  safety_guardrail: '安全合规护栏',
}

export default function PromptsPage() {
  const qc = useQueryClient()
  const [scene, setScene] = useState<string | null>(null)
  const [feedback, setFeedback] = useState('')
  const [draft, setDraft] = useState<PromptRow | null>(null)

  const { data, isLoading, error } = useQuery({
    queryKey: ['prompts'],
    queryFn: fetchPrompts,
  })

  const current = data?.find((p) => p.scene === scene) ?? data?.[0]

  const optimizeMutation = useMutation({
    mutationFn: () => optimizePrompt(current!.scene, feedback),
    onSuccess: (row) => {
      setDraft(row)
      message.success('已生成优化草稿，确认后可激活')
    },
    onError: (e: Error) => message.error(e.message),
  })

  const activateMutation = useMutation({
    mutationFn: (id: number) => activatePrompt(id),
    onSuccess: () => {
      message.success('已激活新版本')
      setDraft(null)
      setFeedback('')
      qc.invalidateQueries({ queryKey: ['prompts'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  return (
    <div>
      <Typography.Title level={4} style={{ marginTop: 0 }}>
        提示词管理
      </Typography.Title>

      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 16 }}
        message="提示词优化增强"
        description="填写你的改进诉求（如「更简洁」「增加对老年患者的通俗解释」），系统会调用大模型生成候选版本草稿，人工确认后激活，原版本保留可回滚。"
      />

      {error && (
        <Alert type="error" showIcon message="加载失败" description={(error as Error).message} />
      )}

      <Row gutter={16}>
        <Col xs={24} md={7}>
          <Card size="small" title="场景列表" loading={isLoading}>
            <List
              size="small"
              dataSource={data ?? []}
              locale={{ emptyText: '暂无' }}
              renderItem={(item) => (
                <List.Item
                  onClick={() => {
                    setScene(item.scene)
                    setDraft(null)
                  }}
                  style={{
                    cursor: 'pointer',
                    background: current?.scene === item.scene ? '#e6f4ff' : undefined,
                    paddingInline: 8,
                    borderRadius: 6,
                  }}
                >
                  <div>
                    <div>{SCENE_LABEL[item.scene] || item.scene}</div>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      {item.scene}
                    </Typography.Text>
                  </div>
                </List.Item>
              )}
            />
          </Card>
        </Col>

        <Col xs={24} md={17}>
          <Card
            size="small"
            title={current ? `当前提示词：${SCENE_LABEL[current.scene] || current.scene}` : '当前提示词'}
            loading={isLoading}
          >
            <div
              className="mono"
              style={{
                background: '#fafafa',
                padding: 12,
                borderRadius: 6,
                maxHeight: 320,
                overflow: 'auto',
                marginBottom: 16,
              }}
            >
              {current?.content ?? '-'}
            </div>

            <Typography.Text strong>优化诉求</Typography.Text>
            <Input.TextArea
              style={{ margin: '8px 0 12px' }}
              rows={3}
              value={feedback}
              onChange={(e) => setFeedback(e.target.value)}
              placeholder="例如：语言更口语化，面向 60 岁以上患者；强调用药提醒的依从性"
            />
            <Button
              type="primary"
              icon={<BulbOutlined />}
              disabled={!feedback.trim() || !current}
              loading={optimizeMutation.isPending}
              onClick={() => optimizeMutation.mutate()}
            >
              生成优化草稿
            </Button>

            {draft && (
              <Card
                size="small"
                style={{ marginTop: 16 }}
                title={
                  <Space>
                    <span>优化草稿</span>
                    <Tag color="orange">{draft.status}</Tag>
                    <Tag>v{draft.version}</Tag>
                  </Space>
                }
                extra={
                  <Button
                    type="primary"
                    size="small"
                    icon={<CheckOutlined />}
                    loading={activateMutation.isPending}
                    onClick={() => activateMutation.mutate(draft.id)}
                  >
                    激活此版本
                  </Button>
                }
              >
                <div className="mono" style={{ maxHeight: 260, overflow: 'auto' }}>
                  {draft.content}
                </div>
              </Card>
            )}
          </Card>
        </Col>
      </Row>
    </div>
  )
}
