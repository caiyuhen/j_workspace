import { CheckCircleOutlined } from '@ant-design/icons'
import { Button, Card, Space, Tag, Typography } from 'antd'
import dayjs from 'dayjs'

import { PHASE, TASK_STATUS, TASK_STATUS_COLOR, dictLabel } from '../labels'
import type { TaskItem } from '../api/types'

interface Props {
  task: TaskItem
  onComplete: (task: TaskItem) => void
}

const CATEGORY_COLOR: Record<string, string> = {
  血糖: 'magenta',
  血压: 'volcano',
  体重: 'cyan',
  用药: 'purple',
  运动: 'green',
  饮食: 'orange',
  心理: 'geekblue',
}

const categoryColor = (category: string) =>
  CATEGORY_COLOR[category] ?? CATEGORY_COLOR[category.slice(0, 2)] ?? 'default'

export default function TaskCard({ task, onComplete }: Props) {
  const overdue =
    task.status === 'PENDING' && task.dueAt != null && dayjs(task.dueAt).isBefore(dayjs())

  return (
    <Card size="small" style={{ marginBottom: 10 }}>
      <Space wrap style={{ marginBottom: 6 }}>
        <Tag color={categoryColor(task.category)}>{task.category}</Tag>
        <Tag color={TASK_STATUS_COLOR[task.status]}>{dictLabel(TASK_STATUS, task.status)}</Tag>
        <Tag>{dictLabel(PHASE, task.phase)}</Tag>
        {task.isMust && <Tag color="red">必做</Tag>}
        {overdue && <Tag color="error">已超期</Tag>}
      </Space>

      <Typography.Paragraph strong style={{ marginBottom: 4 }}>
        {task.title}
      </Typography.Paragraph>

      {task.content && (
        <Typography.Paragraph type="secondary" style={{ fontSize: 13, marginBottom: 6 }}>
          {task.content}
        </Typography.Paragraph>
      )}

      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        频次：{task.frequency || '-'} ｜ 截止：
        {task.dueAt ? dayjs(task.dueAt).format('YYYY-MM-DD HH:mm') : '-'}
      </Typography.Text>

      {task.status === 'PENDING' && (
        <div style={{ marginTop: 10 }}>
          <Button
            type="primary"
            size="small"
            icon={<CheckCircleOutlined />}
            onClick={() => onComplete(task)}
          >
            完成任务
          </Button>
        </div>
      )}
    </Card>
  )
}
