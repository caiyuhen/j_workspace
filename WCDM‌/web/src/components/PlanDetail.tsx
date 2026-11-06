import { Alert, Card, Collapse, Descriptions, Empty, Space, Table, Tag, Typography } from 'antd'

import {
  CONFIRMATION,
  GOAL_TYPE,
  PHASE,
  PLAN_STATUS,
  PLAN_STATUS_COLOR,
  dictLabel,
} from '../labels'
import type {
  BaselineMetric,
  Goal,
  NutritionRule,
  PlanDetail as PlanDetailData,
} from '../api/types'

const fmt = (v: unknown) => (v === null || v === undefined || v === '' ? '-' : String(v))

function JsonBlock({ title, value }: { title?: string; value: unknown }) {
  if (value === null || value === undefined) return <Typography.Text type="secondary">无</Typography.Text>
  if (Array.isArray(value) && value.length === 0)
    return <Typography.Text type="secondary">无</Typography.Text>
  if (typeof value === 'object' && Object.keys(value as object).length === 0)
    return <Typography.Text type="secondary">无</Typography.Text>
  return (
    <div className="mono">
      {title ? `${title}\n` : ''}
      {JSON.stringify(value, null, 2)}
    </div>
  )
}

function GoalCard({ goal }: { goal: Goal }) {
  return (
    <Card
      size="small"
      style={{ marginBottom: 12 }}
      title={
        <Space wrap>
          <Tag color="geekblue">{dictLabel(PHASE, goal.phase)}</Tag>
          <Tag>{dictLabel(GOAL_TYPE, goal.type)}</Tag>
          <span>{goal.goalCode || '目标'}</span>
        </Space>
      }
    >
      <Typography.Paragraph style={{ marginBottom: 8 }}>
        {goal.description || '-'}
      </Typography.Paragraph>
      {goal.period && (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          周期：{goal.period}
        </Typography.Text>
      )}
      {goal.targets.length > 0 && (
        <Table
          size="small"
          style={{ marginTop: 8 }}
          pagination={false}
          rowKey={(r) => `${r.metric}-${r.code}-${String(r.value)}`}
          dataSource={goal.targets}
          columns={[
            { title: '指标', dataIndex: 'metric' },
            { title: '编码', dataIndex: 'code', render: fmt },
            { title: '判定', dataIndex: 'operator', render: fmt },
            { title: '靶值', dataIndex: 'value', render: fmt },
            { title: '单位', dataIndex: 'unit', render: fmt },
          ]}
        />
      )}
    </Card>
  )
}

export default function PlanDetailView({ plan }: { plan: PlanDetailData }) {
  const groupedGoals = plan.goals.reduce<Record<string, Goal[]>>((acc, g) => {
    ;(acc[g.phase] ||= []).push(g)
    return acc
  }, {})

  return (
    <div>
      {plan.confirmation === 'PENDING' && (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 16 }}
          message="计划待医护确认"
          description="该计划为草稿，须经医护人员在院外系统确认后，方可生成任务与参与评估。"
        />
      )}
      {plan.confirmation === 'REJECTED' && (
        <Alert
          type="error"
          showIcon
          style={{ marginBottom: 16 }}
          message="计划已被驳回"
          description="该版本已归档，系统已依据驳回意见自动重生成了一版新草稿，请查看最新计划。"
        />
      )}

      <Card
        title={
          <Space wrap>
            <span>{plan.title}</span>
            <Tag color={PLAN_STATUS_COLOR[plan.status] || 'default'}>
              {dictLabel(PLAN_STATUS, plan.status)}
            </Tag>
            <Tag color="orange">{dictLabel(CONFIRMATION, plan.confirmation)}</Tag>
          </Space>
        }
        style={{ marginBottom: 16 }}
      >
        <Descriptions size="small" column={{ xs: 1, sm: 2, lg: 3 }} bordered>
          <Descriptions.Item label="计划 ID">{plan.id}</Descriptions.Item>
          <Descriptions.Item label="OOH 计划 ID">{fmt(plan.oohPlanId)}</Descriptions.Item>
          <Descriptions.Item label="有效期">
            {fmt(plan.validFrom)} ~ {fmt(plan.validTo)}
          </Descriptions.Item>
          <Descriptions.Item label="生成时间">{fmt(plan.createTime)}</Descriptions.Item>
          <Descriptions.Item label="患者 ID">{plan.patientId}</Descriptions.Item>
          <Descriptions.Item label="备注">{fmt(plan.note)}</Descriptions.Item>
        </Descriptions>

        {plan.recentTrend && (
          <Typography.Paragraph type="secondary" style={{ marginTop: 12, marginBottom: 0 }}>
            近期趋势：{plan.recentTrend}
          </Typography.Paragraph>
        )}
      </Card>

      <Card size="small" title="基线健康指标" style={{ marginBottom: 16 }}>
        {plan.baselineMetrics.length === 0 ? (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无基线指标" />
        ) : (
          <Table<BaselineMetric>
            size="small"
            rowKey="id"
            pagination={false}
            dataSource={plan.baselineMetrics}
            columns={[
              { title: '指标', dataIndex: 'name', render: fmt },
              { title: '编码', dataIndex: 'code', render: fmt },
              { title: '数值', dataIndex: 'value', render: fmt },
              { title: '单位', dataIndex: 'unit', render: fmt },
              {
                title: '参考范围',
                render: (_, r) =>
                  r.referenceRangeLow == null && r.referenceRangeUp == null
                    ? '-'
                    : `${fmt(r.referenceRangeLow)} ~ ${fmt(r.referenceRangeUp)}`,
              },
              {
                title: '血压',
                render: (_, r) =>
                  r.systolic == null && r.diastolic == null
                    ? '-'
                    : `${fmt(r.systolic)}/${fmt(r.diastolic)}`,
              },
              {
                title: '状态',
                dataIndex: 'status',
                render: (v) => (v ? <Tag>{String(v)}</Tag> : '-'),
              },
            ]}
          />
        )}
      </Card>

      <Card size="small" title="诊断与生活方式评估" style={{ marginBottom: 16 }}>
        <Typography.Text strong>诊断</Typography.Text>
        <div style={{ margin: '8px 0 16px' }}>
          {plan.diagnoses.length === 0 ? (
            <Typography.Text type="secondary">无</Typography.Text>
          ) : (
            <Space direction="vertical" style={{ width: '100%' }}>
              {plan.diagnoses.map((d) => (
                <div key={d.id}>
                  <Tag color="red">{d.disease}</Tag>
                  <Typography.Text type="secondary">{d.detail}</Typography.Text>
                </div>
              ))}
            </Space>
          )}
        </div>

        <Typography.Text strong>生活方式</Typography.Text>
        <Table
          size="small"
          style={{ marginTop: 8 }}
          rowKey="id"
          pagination={false}
          dataSource={plan.lifestyle}
          locale={{ emptyText: '无' }}
          columns={[
            { title: '类别', dataIndex: 'category' },
            { title: '现状', dataIndex: 'finding', render: fmt },
            { title: '问题', dataIndex: 'issue', render: fmt },
          ]}
        />
      </Card>

      <Card size="small" title="SMART 目标设定" style={{ marginBottom: 16 }}>
        {plan.goals.length === 0 ? (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无目标" />
        ) : (
          Object.entries(groupedGoals).map(([phase, goals]) => (
            <div key={phase} style={{ marginBottom: 12 }}>
              <Typography.Title level={5} style={{ marginTop: 0 }}>
                {dictLabel(PHASE, phase)}阶段（{goals.length}）
              </Typography.Title>
              {goals.map((g) => (
                <GoalCard key={g.id} goal={g} />
              ))}
            </div>
          ))
        )}
      </Card>

      <Card size="small" title="核心执行方案" style={{ marginBottom: 16 }}>
        <Typography.Text strong>营养管理规则</Typography.Text>
        <Table<NutritionRule>
          size="small"
          style={{ marginTop: 8, marginBottom: 16 }}
          rowKey="id"
          pagination={false}
          dataSource={plan.nutritionRules}
          locale={{ emptyText: '无' }}
          columns={[
            { title: '项目', dataIndex: 'item' },
            { title: '规则', dataIndex: 'rule', render: fmt },
            { title: '判定', dataIndex: 'operator', render: fmt },
            { title: '数值', dataIndex: 'value', render: fmt },
            { title: '单位', dataIndex: 'unit', render: fmt },
          ]}
        />

        <Typography.Text strong>运动方案</Typography.Text>
        <Table
          size="small"
          style={{ marginTop: 8, marginBottom: 16 }}
          rowKey="id"
          pagination={false}
          dataSource={plan.exercisePlan}
          locale={{ emptyText: '无' }}
          columns={[
            { title: '模块', dataIndex: 'module', render: fmt },
            { title: '类型', dataIndex: 'type', render: fmt },
            { title: '时机', dataIndex: 'timing', render: fmt },
            { title: '频次', dataIndex: 'frequency', render: fmt },
            { title: '时长(分)', dataIndex: 'durationMin', render: fmt },
            { title: '拆分建议', dataIndex: 'splitOption', render: fmt },
          ]}
        />

        <Typography.Text strong>预测性干预</Typography.Text>
        <Table
          size="small"
          style={{ marginTop: 8 }}
          rowKey="id"
          pagination={false}
          dataSource={plan.predictiveIntervention}
          locale={{ emptyText: '无' }}
          columns={[
            { title: '类型', dataIndex: 'type' },
            { title: '措施', dataIndex: 'action', render: fmt },
          ]}
        />
      </Card>

      <Collapse
        items={[
          {
            key: 'risk',
            label: '风险识别',
            children: <JsonBlock title="" value={plan.riskIdentification} />,
          },
          {
            key: 'disease',
            label: '疾病干预',
            children: <JsonBlock title="" value={plan.diseaseIntervention} />,
          },
          {
            key: 'psych',
            label: '心理与作息',
            children: <JsonBlock title="" value={plan.psychologyRoutine} />,
          },
          {
            key: 'track',
            label: '追踪与调整',
            children: <JsonBlock title="" value={plan.trackingAdjustment} />,
          },
          {
            key: 'raw',
            label: '完整计划 JSON',
            children: <JsonBlock title="" value={plan.planContent} />,
          },
          {
            key: 'validation',
            label:
              plan.validationLog.length === 0
                ? '校验追溯（LOOP）'
                : `校验追溯（LOOP，共 ${plan.validationLog.length} 次尝试）`,
            children:
              plan.validationLog.length === 0 ? (
                <Typography.Text type="secondary">
                  无记录（本计划生成于 LOOP 校验启用之前）
                </Typography.Text>
              ) : (
                <Space direction="vertical" style={{ width: '100%' }}>
                  {plan.validationLog.map((entry) => (
                    <div key={entry.attempt}>
                      <Tag color={entry.issues.length === 0 ? 'green' : 'red'}>
                        第 {entry.attempt} 次
                        {entry.issues.length === 0
                          ? '：校验通过'
                          : `：${entry.issues.length} 项待修正`}
                      </Tag>
                      {entry.issues.length > 0 && (
                        <ul style={{ margin: '4px 0 0', paddingLeft: 20 }}>
                          {entry.issues.map((issue) => (
                            <li key={issue}>{issue}</li>
                          ))}
                        </ul>
                      )}
                    </div>
                  ))}
                </Space>
              ),
          },
        ]}
      />
    </div>
  )
}
