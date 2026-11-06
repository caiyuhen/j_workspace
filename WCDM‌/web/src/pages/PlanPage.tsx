import { useState } from 'react'
import { ReloadOutlined, ThunderboltOutlined } from '@ant-design/icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert,
  Button,
  Card,
  Empty,
  Popconfirm,
  Skeleton,
  Space,
  Steps,
  Typography,
  message,
} from 'antd'

import { ApiError } from '../api/client'
import { fetchLatestPlan } from '../api/endpoints'
import { streamGeneratePlan, streamRegeneratePlan } from '../api/sse'
import type { PlanDetail, StageEntry } from '../api/types'
import PlanDetailView from '../components/PlanDetail'

const STAGE_LABELS: Record<string, string> = {
  patient_data: '患者数据提取',
  patient_summary: '患者画像整理',
  rag: 'RAG 检索准备',
  plan_generation: '管理计划生成',
  ooh_sync: 'OOH 下发',
}

/** 生成流程的固定环节顺序，用于展示「当前进行到哪一步」 */
const STAGE_ORDER = ['patient_data', 'patient_summary', 'rag', 'plan_generation', 'ooh_sync']

function latestStageEntries(stageLog: StageEntry[] = []) {
  const latest = new Map<string, StageEntry>()
  stageLog.forEach((entry) => latest.set(entry.stage, entry))
  return Array.from(latest.values())
}

function stageStatus(entry: StageEntry): 'finish' | 'error' {
  return entry.status === 'passed' ? 'finish' : 'error'
}

function stageDescription(entry: StageEntry) {
  const prefix = `第 ${entry.attempt} 次`
  const issues = entry.issues?.length ? entry.issues.join('；') : '校验通过'
  return `${prefix}：${issues}`
}

/** 按固定五环节渲染进度：已完成的显示结果，首个未完成的显示「进行中」，其余等待 */
function streamStageItems(stages: StageEntry[]) {
  const latest = new Map<string, StageEntry>()
  stages.forEach((entry) => latest.set(entry.stage, entry))
  return STAGE_ORDER.map((stage, idx) => {
    const entry = latest.get(stage)
    const prevPassed = STAGE_ORDER.slice(0, idx).every(
      (name) => latest.get(name)?.status === 'passed',
    )
    return {
      title: STAGE_LABELS[stage] || stage,
      status: entry
        ? stageStatus(entry)
        : ((prevPassed ? 'process' : 'wait') as 'process' | 'wait'),
      description: entry ? stageDescription(entry) : undefined,
    }
  })
}

export default function PlanPage() {
  const qc = useQueryClient()
  const { data, isLoading, isFetching, error, refetch } = useQuery({
    queryKey: ['plan', 'latest'],
    queryFn: fetchLatestPlan,
    retry: false,
  })

  const [streamStages, setStreamStages] = useState<StageEntry[]>([])
  const [streamRunning, setStreamRunning] = useState(false)
  const [streamAction, setStreamAction] = useState<'generate' | 'regenerate' | null>(null)

  const runPlanStream = (
    action: 'generate' | 'regenerate',
    stream: typeof streamGeneratePlan,
    successMessage: string,
  ) => {
    setStreamAction(action)
    setStreamStages([])
    setStreamRunning(true)
    void stream({
      onStage: (entry) => setStreamStages((prev) => [...prev, entry]),
      onDone: (nextPlan) => {
        setStreamRunning(false)
        setStreamStages([])
        qc.setQueryData(['plan', 'latest'], nextPlan)
        message.success(successMessage)
      },
      onError: (msg) => {
        // 保留已收到的进度，便于查看卡在哪一环。
        setStreamRunning(false)
        message.error(msg)
      },
    })
  }

  const handleGenerate = () =>
    runPlanStream('generate', streamGeneratePlan, '健康管理计划已生成')
  const handleRegenerate = () =>
    runPlanStream('regenerate', streamRegeneratePlan, '已重新生成健康管理计划')

  const plan: PlanDetail | undefined = data
  const missingPlan = error instanceof ApiError && error.code === 404
  const stageItems = latestStageEntries(plan?.stageLog || []).map((entry) => ({
    title: STAGE_LABELS[entry.stage] || entry.stage,
    status: stageStatus(entry),
    description: stageDescription(entry),
  }))
  const activeStreamTitle =
    streamAction === 'regenerate' ? '重新生成进度' : '首次生成进度'
  const activeStreamItems = streamStageItems(streamStages)

  return (
    <div>
      <Space style={{ marginBottom: 16, width: '100%', justifyContent: 'space-between' }}>
        <Typography.Title level={4} style={{ margin: 0 }}>
          健康管理计划
        </Typography.Title>
        <Space>
          <Popconfirm
            title="重新生成健康管理计划？"
            description="当前计划将被归档，系统会重跑五个环节生成新版草稿。"
            okText="重新生成"
            cancelText="取消"
            disabled={!plan || streamRunning}
            onConfirm={handleRegenerate}
          >
            <Button
              danger
              icon={<ThunderboltOutlined />}
              loading={streamRunning && streamAction === 'regenerate'}
              disabled={!plan}
            >
              重新生成
            </Button>
          </Popconfirm>
          <Button
            icon={<ReloadOutlined />}
            loading={isFetching}
            onClick={() => {
              qc.invalidateQueries({ queryKey: ['plan', 'latest'] })
              void refetch()
            }}
          >
            刷新
          </Button>
        </Space>
      </Space>

      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 16 }}
        message="计划规则"
        description="计划页改为显式发起：点击“一键生成计划”后，系统会按患者数据提取、画像整理、RAG 检索准备、计划生成、OOH 下发五个环节执行 LOOP 校验。生成通过后落为草稿，须经医护人员在院外系统确认后方可生成任务与参与评估。已有计划时，可用右上角“重新生成”归档旧版并重跑。"
      />

      {(streamRunning || streamStages.length > 0) && (
        <Card
          title={activeStreamTitle}
          style={{ marginBottom: 16 }}
          extra={
            <Typography.Text type={streamRunning ? 'secondary' : 'danger'}>
              {streamRunning ? '进行中' : '已中断'}
            </Typography.Text>
          }
        >
          <Steps direction="vertical" size="small" items={activeStreamItems} />
        </Card>
      )}

      {isLoading ? (
        <Card>
          <Skeleton active paragraph={{ rows: 8 }} />
        </Card>
      ) : plan ? (
        <Space direction="vertical" size={16} style={{ width: '100%' }}>
          {stageItems.length > 0 && (
            <Card title="生成环节追溯">
              <Steps direction="vertical" size="small" items={stageItems} />
            </Card>
          )}
          <PlanDetailView plan={plan} />
        </Space>
      ) : missingPlan ? (
        <Card>
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description="当前暂无健康管理计划，请显式发起生成。"
          >
            <Button
              type="primary"
              icon={<ThunderboltOutlined />}
              loading={streamRunning && streamAction === 'generate'}
              onClick={handleGenerate}
            >
              一键生成计划
            </Button>
          </Empty>
          <Steps
            direction="vertical"
            size="small"
            style={{ marginTop: 24 }}
            items={
              streamRunning || streamStages.length > 0
                ? activeStreamItems
                : [
                    { title: '患者数据提取', description: '拉取设备数据、量表结果、任务完成、诊次信息' },
                    { title: '患者画像整理', description: '统一成计划生成所需的 patient_context' },
                    { title: 'RAG 检索准备', description: '基于病种和诊断整理检索主题' },
                    { title: '管理计划生成', description: '大模型生成并执行 LOOP 校验' },
                    { title: 'OOH 下发', description: '将计划同步到院外管理系统' },
                  ]
            }
          />
        </Card>
      ) : error ? (
        <Alert type="error" showIcon message="加载失败" description={(error as Error).message} />
      ) : null}
    </div>
  )
}
