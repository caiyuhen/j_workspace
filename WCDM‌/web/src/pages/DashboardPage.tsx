import { ExperimentOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert,
  Button,
  Card,
  Col,
  Empty,
  Row,
  Select,
  Space,
  Statistic,
  Table,
  Tag,
  Typography,
  message,
} from 'antd'
import dayjs from 'dayjs'
import { useEffect, useState } from 'react'

import { evaluate, fetchAssessChart, fetchAssessHistory } from '../api/endpoints'
import EChart from '../components/EChart'
import { LEVEL_COLOR } from '../labels'
import type { Dimension } from '../api/types'

export default function DashboardPage() {
  const qc = useQueryClient()
  const [assessmentId, setAssessmentId] = useState<number | null>(null)

  const historyQuery = useQuery({
    queryKey: ['assess', 'history'],
    queryFn: () => fetchAssessHistory(20),
  })

  useEffect(() => {
    if (assessmentId === null && historyQuery.data && historyQuery.data.length > 0) {
      setAssessmentId(historyQuery.data[0].id)
    }
  }, [historyQuery.data, assessmentId])

  const chartQuery = useQuery({
    queryKey: ['assess', 'chart', assessmentId],
    queryFn: () => fetchAssessChart(assessmentId as number),
    enabled: assessmentId != null,
  })

  const evalMutation = useMutation({
    mutationFn: () => evaluate('weekly'),
    onSuccess: (a) => {
      message.success('评估完成')
      setAssessmentId(a.id)
      qc.invalidateQueries({ queryKey: ['assess', 'history'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const bundle = chartQuery.data
  const assessment = bundle?.assessment

  return (
    <div>
      <Space style={{ marginBottom: 16, width: '100%', justifyContent: 'space-between' }}>
        <Typography.Title level={4} style={{ margin: 0 }}>
          评估看板
        </Typography.Title>
        <Space>
          {historyQuery.data && historyQuery.data.length > 0 && (
            <Select
              style={{ width: 240 }}
              value={assessmentId ?? undefined}
              onChange={(v) => setAssessmentId(v)}
              options={historyQuery.data.map((a) => ({
                value: a.id,
                label: `${a.generatedAt ? dayjs(a.generatedAt).format('YYYY-MM-DD HH:mm') : '评估 #' + a.id} · ${a.totalScore} 分（${a.level}）`,
              }))}
            />
          )}
          <Button
            type="primary"
            icon={<ExperimentOutlined />}
            loading={evalMutation.isPending}
            onClick={() => evalMutation.mutate()}
          >
            立即评估
          </Button>
        </Space>
      </Space>

      <Alert
        type="info"
        showIcon
        style={{ marginBottom: 16 }}
        message="七维评估说明"
        description="依据周期内已完成任务，对血糖、血压、体重BMI、用药依从、运动、饮食、心理作息七个维度加权打分；无相关任务时按中性分 60 计入。总分 ≥90 优、≥75 良、≥60 中，其余为差。"
      />

      {chartQuery.error && (
        <Alert
          type="error"
          showIcon
          style={{ marginBottom: 16 }}
          message="图表加载失败"
          description={(chartQuery.error as Error).message}
        />
      )}

      {!assessmentId && !historyQuery.isLoading ? (
        <Card>
          <Empty description="暂无评估记录，点击右上角「立即评估」生成首份七维评估" />
        </Card>
      ) : (
        <>
          <Row gutter={16} style={{ marginBottom: 16 }}>
            <Col xs={24} lg={8}>
              <Card style={{ marginBottom: 16 }}>
                <Statistic
                  title="综合得分"
                  value={assessment?.totalScore ?? 0}
                  suffix="/ 100"
                  valueStyle={{ color: '#1677ff' }}
                />
                <div style={{ marginTop: 12 }}>
                  <Space>
                    <span>健康等级</span>
                    {assessment && (
                      <Tag color={LEVEL_COLOR[assessment.level] || 'default'}>
                        {assessment.level}
                      </Tag>
                    )}
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      {assessment?.generatedAt
                        ? dayjs(assessment.generatedAt).format('YYYY-MM-DD HH:mm')
                        : ''}
                    </Typography.Text>
                  </Space>
                </div>
              </Card>

              <Card size="small" title="各维度明细">
                <Table<Dimension>
                  size="small"
                  rowKey="dimension"
                  pagination={false}
                  dataSource={assessment?.dimensions ?? []}
                  columns={[
                    { title: '维度', dataIndex: 'dimension' },
                    { title: '得分', dataIndex: 'score' },
                    { title: '权重', dataIndex: 'weight' },
                    {
                      title: '完成',
                      render: (_, r) => `${r.completed}/${r.total}`,
                    },
                  ]}
                />
              </Card>
            </Col>

            <Col xs={24} lg={16}>
              <Card size="small" title="七维雷达图">
                {bundle ? (
                  <EChart option={bundle.charts.radar} height={360} />
                ) : (
                  <div style={{ height: 360 }} />
                )}
              </Card>
            </Col>
          </Row>

          <Row gutter={16}>
            <Col xs={24} lg={12}>
              <Card size="small" title="各维度任务完成率">
                {bundle ? <EChart option={bundle.charts.completion} height={320} /> : null}
              </Card>
            </Col>
            <Col xs={24} lg={12}>
              <Card size="small" title="评估总分趋势">
                {bundle ? <EChart option={bundle.charts.trend} height={320} /> : null}
              </Card>
            </Col>
          </Row>
        </>
      )}

      <div className="compliance-note">本内容仅供参考，不能替代专业医疗诊断</div>
    </div>
  )
}
