import { PlusOutlined, ReloadOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert,
  Button,
  Calendar,
  Card,
  Col,
  Empty,
  InputNumber,
  Modal,
  Row,
  Space,
  Spin,
  Tabs,
  Typography,
  message,
} from 'antd'
import dayjs, { type Dayjs } from 'dayjs'
import { useState } from 'react'

import { completeTask, fetchTasks, generateTasks } from '../api/endpoints'
import TaskCard from '../components/TaskCard'
import { TASK_STATUS } from '../labels'
import type { TaskItem, TaskStatus } from '../api/types'

const COLUMNS: { status: TaskStatus; title: string }[] = [
  { status: 'PENDING', title: TASK_STATUS.PENDING },
  { status: 'DONE', title: TASK_STATUS.DONE },
  { status: 'EXPIRED', title: TASK_STATUS.EXPIRED },
]

export default function TasksPage() {
  const qc = useQueryClient()
  const [completing, setCompleting] = useState<TaskItem | null>(null)
  const [value, setValue] = useState<number | null>(null)

  const { data, isLoading, isFetching, error, refetch } = useQuery({
    queryKey: ['tasks'],
    queryFn: fetchTasks,
  })

  const genMutation = useMutation({
    mutationFn: generateTasks,
    onSuccess: () => {
      message.success('任务已生成')
      qc.invalidateQueries({ queryKey: ['tasks'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const doneMutation = useMutation({
    mutationFn: ({ id, v }: { id: number; v: number | null }) =>
      completeTask(id, v ?? undefined),
    onSuccess: () => {
      message.success('已打卡完成')
      setCompleting(null)
      setValue(null)
      qc.invalidateQueries({ queryKey: ['tasks'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const tasks = data?.tasks ?? []
  const blocked = data?.blocked === true
  const byStatus = (status: TaskStatus) => tasks.filter((t) => t.status === status)

  const board = (
    <Row gutter={16}>
      {COLUMNS.map((col) => (
        <Col xs={24} md={8} key={col.status}>
          <Card
            size="small"
            title={`${col.title}（${byStatus(col.status).length}）`}
            styles={{ body: { background: '#fafafa', minHeight: 160 } }}
          >
            {byStatus(col.status).length === 0 ? (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无任务" />
            ) : (
              byStatus(col.status).map((t) => (
                <TaskCard key={t.id} task={t} onComplete={setCompleting} />
              ))
            )}
          </Card>
        </Col>
      ))}
    </Row>
  )

  const cellRender = (current: Dayjs) => {
    const dayTasks = tasks.filter(
      (t) => t.dueAt && dayjs(t.dueAt).format('YYYY-MM-DD') === current.format('YYYY-MM-DD'),
    )
    if (dayTasks.length === 0) return null
    return (
      <ul style={{ margin: 0, paddingLeft: 14, fontSize: 12 }}>
        {dayTasks.map((t) => (
          <li key={t.id} style={{ color: t.status === 'DONE' ? '#8c8c8c' : '#1677ff' }}>
            {t.title}
          </li>
        ))}
      </ul>
    )
  }

  return (
    <div>
      <Space style={{ marginBottom: 16, width: '100%', justifyContent: 'space-between' }}>
        <Typography.Title level={4} style={{ margin: 0 }}>
          任务看板
        </Typography.Title>
        <Space>
          <Button
            icon={<PlusOutlined />}
            loading={genMutation.isPending}
            disabled={blocked}
            onClick={() => genMutation.mutate()}
          >
            生成任务
          </Button>
          <Button
            icon={<ReloadOutlined />}
            loading={isFetching}
            onClick={() => {
              qc.invalidateQueries({ queryKey: ['tasks'] })
              void refetch()
            }}
          >
            刷新
          </Button>
        </Space>
      </Space>

      {blocked && (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 16 }}
          message={data?.reason === 'NO_PLAN' ? '尚无健康管理计划' : '计划待医护确认'}
          description={
            data?.reason === 'NO_PLAN'
              ? '请先在「健康管理计划」页生成计划，并经医护人员确认后方可生成任务与参与评估。'
              : '当前计划已生成草稿，须经医护人员在院外系统确认（confirmation 变为「已确认」）后，方可生成任务与参与评估。'
          }
        />
      )}

      {!blocked && data?.needGenerate && (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 16 }}
          message="当前无有效任务"
          description="任务不存在、已全部完成或已过期，系统可依据当前健康管理计划重新生成一批任务。"
          action={
            <Button
              type="primary"
              size="small"
              loading={genMutation.isPending}
              onClick={() => genMutation.mutate()}
            >
              立即生成
            </Button>
          }
        />
      )}

      {error && (
        <Alert type="error" showIcon message="加载失败" description={(error as Error).message} />
      )}

      {isLoading ? (
        <div style={{ textAlign: 'center', padding: 60 }}>
          <Spin />
        </div>
      ) : (
        <Tabs
          items={[
            { key: 'board', label: '看板视图', children: board },
            {
              key: 'calendar',
              label: '日历视图',
              children: (
                <Card styles={{ body: { padding: 8 } }}>
                  <Calendar cellRender={cellRender} />
                </Card>
              ),
            },
          ]}
        />
      )}

      <Modal
        open={completing !== null}
        title={`完成打卡：${completing?.title ?? ''}`}
        okText="确认完成"
        cancelText="取消"
        confirmLoading={doneMutation.isPending}
        onCancel={() => {
          setCompleting(null)
          setValue(null)
        }}
        onOk={() => {
          if (completing) doneMutation.mutate({ id: completing.id, v: value })
        }}
      >
        <Typography.Paragraph type="secondary">
          可填写本次测量的数值（如血糖 mmol/L、血压 mmHg、步数等），用于后续七维评估。
        </Typography.Paragraph>
        <InputNumber
          style={{ width: '100%' }}
          placeholder="数值（可选）"
          value={value}
          onChange={(v) => setValue(v)}
        />
      </Modal>
    </div>
  )
}
