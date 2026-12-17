const api = require('../../utils/api')
const { requireLogin } = require('../../utils/request')
const L = require('../../utils/labels')

const PLAN_STATUS_CLASS = {
  DRAFT: 'tag-gray',
  CONFIRMED: 'tag-blue',
  ACTIVE: 'tag-green',
  ARCHIVED: 'tag-gray',
}

const STAGE_LABEL = {
  patient_data: '患者数据提取',
  patient_summary: '患者画像整理',
  rag: 'RAG 检索准备',
  plan_generation: '管理计划生成',
  ooh_sync: 'OOH 下发',
}

function fmtDate(iso) {
  if (!iso) return '-'
  return String(iso).slice(0, 10)
}

function withKeys(prefix, items) {
  return items.map((it, i) => Object.assign({ k: prefix + '-' + i }, it))
}

function metricItem(m) {
  let val = m.value
  if ((val == null || val === '') && m.systolic != null && m.diastolic != null) {
    val = m.systolic + '/' + m.diastolic
  }
  const range =
    m.referenceRangeLow != null || m.referenceRangeUp != null
      ? '参考 ' +
        (m.referenceRangeLow == null ? '' : m.referenceRangeLow) +
        '~' +
        (m.referenceRangeUp == null ? '' : m.referenceRangeUp)
      : ''
  const desc = [range, m.status ? '状态 ' + m.status : ''].filter(Boolean).join(' · ')
  return {
    title: (m.name || m.code || '') + '  ' + (val == null || val === '' ? '-' : val) + (m.unit || ''),
    desc,
  }
}

function buildSections(plan) {
  const sections = []

  sections.push({
    key: 'metrics',
    title: '基础指标',
    expanded: true,
    items: withKeys('metrics', (plan.baselineMetrics || []).map(metricItem)),
  })
  sections.push({
    key: 'diagnoses',
    title: '诊断信息',
    expanded: false,
    items: withKeys(
      'diagnoses',
      (plan.diagnoses || []).map((d) => ({ title: d.disease || '', desc: d.detail || '' })),
    ),
  })
  sections.push({
    key: 'lifestyle',
    title: '生活方式盘点',
    expanded: false,
    items: withKeys(
      'lifestyle',
      (plan.lifestyle || []).map((x) => ({
        title: x.category || '',
        desc: [x.finding, x.issue].filter(Boolean).join(' · '),
      })),
    ),
  })
  sections.push({
    key: 'goals',
    title: 'SMART 目标',
    expanded: true,
    items: withKeys(
      'goals',
      (plan.goals || []).map((g) => ({
        title: '[' + L.label(L.PHASE, g.phase) + '] ' + (g.description || g.category || ''),
        desc: [
          (g.targets || [])
            .map(
              (t) =>
                (t.metric || '') +
                ' ' +
                (t.operator || '') +
                ' ' +
                (t.value == null ? '' : t.value) +
                (t.unit || ''),
            )
            .join('；'),
          L.label(L.GOAL_TYPE, g.type),
        ]
          .filter(Boolean)
          .join(' · '),
      })),
    ),
  })
  sections.push({
    key: 'nutrition',
    title: '营养管理',
    expanded: false,
    items: withKeys(
      'nutrition',
      (plan.nutritionRules || []).map((r) => ({
        title: r.item || '',
        desc: [r.rule, r.operator, r.value, r.unit]
          .filter((v) => v != null && v !== '')
          .join(' '),
      })),
    ),
  })
  sections.push({
    key: 'exercise',
    title: '运动计划',
    expanded: false,
    items: withKeys(
      'exercise',
      (plan.exercisePlan || []).map((e) => ({
        title: [e.module, e.type].filter(Boolean).join(' · '),
        desc: [
          e.timing,
          e.frequency,
          e.durationMin ? e.durationMin + ' 分钟' : '',
          e.splitOption,
        ]
          .filter(Boolean)
          .join(' · '),
      })),
    ),
  })
  sections.push({
    key: 'predictive',
    title: '预测性干预',
    expanded: false,
    items: withKeys(
      'predictive',
      (plan.predictiveIntervention || []).map((p) => ({
        title: p.type || '',
        desc: p.action || '',
      })),
    ),
  })

  const jsonSections = [
    ['riskIdentification', '风险识别'],
    ['diseaseIntervention', '疾病干预方案'],
    ['psychologyRoutine', '心理与作息'],
    ['trackingAdjustment', '跟踪与调整'],
  ]
  jsonSections.forEach((pair) => {
    const val = plan[pair[0]]
    if (val == null) return
    sections.push({
      key: pair[0],
      title: pair[1],
      expanded: false,
      items: [],
      monoText: JSON.stringify(val, null, 2),
    })
  })

  const validationLog = plan.validationLog || []
  if (validationLog.length > 0) {
    sections.push({
      key: 'validation',
      title: '校验追溯（LOOP）',
      expanded: false,
      items: withKeys(
        'validation',
        validationLog.map((e) => ({
          title:
            '第 ' +
            e.attempt +
            ' 次' +
            ((e.issues || []).length === 0
              ? '：校验通过'
              : '：' + e.issues.length + ' 项待修正'),
          desc: (e.issues || []).join('；'),
        })),
      ),
    })
  }

  sections.forEach((s) => {
    s.count = s.items.length
  })
  return sections
}

function buildStageItems(plan) {
  const map = {}
  ;(plan.stageLog || []).forEach((item) => {
    map[item.stage] = item
  })
  return Object.keys(map).map((key) => {
    const item = map[key]
    return {
      key,
      title: STAGE_LABEL[key] || key,
      statusText: item.status === 'passed' ? '通过' : '失败',
      statusClass: item.status === 'passed' ? 'tag-green' : 'tag-red',
      desc:
        '第 ' +
        item.attempt +
        ' 次：' +
        ((item.issues || []).length ? item.issues.join('；') : '校验通过'),
    }
  })
}

Page({
  data: {
    loading: true,
    generating: false,
    missing: false,
    plan: null,
    sections: [],
    stageItems: [],
    statusLabel: '',
    statusClass: 'tag-gray',
    confirmLabel: '',
    confirmHint: '',
    validToText: '-',
  },

  onShow() {
    if (!requireLogin()) return
    this.load()
  },

  load() {
    this.setData({ loading: true, missing: false })
    api
      .fetchLatestPlan()
      .then((plan) => {
        this.setData({
          loading: false,
          missing: false,
          plan,
          sections: buildSections(plan),
          stageItems: buildStageItems(plan),
          statusLabel: L.label(L.PLAN_STATUS, plan.status),
          statusClass: PLAN_STATUS_CLASS[plan.status] || 'tag-gray',
          confirmLabel: L.label(L.CONFIRMATION, plan.confirmation),
          confirmHint:
            plan.confirmation === 'PENDING'
              ? '计划为草稿，须经医护人员确认后方可生成任务与参与评估'
              : plan.confirmation === 'REJECTED'
                ? '该版本已被驳回并归档，系统已自动重生成新草稿'
                : '',
          validToText: fmtDate(plan.validTo),
        })
      })
      .catch((err) => {
        const msg = (err && err.message) || ''
        if (msg.indexOf('404') >= 0 || msg.indexOf('计划不存在') >= 0) {
          this.setData({
            loading: false,
            missing: true,
            plan: null,
            sections: [],
            stageItems: [],
          })
          return
        }
        this.setData({ loading: false })
        wx.showToast({ title: msg || '加载失败', icon: 'none', duration: 2500 })
      })
  },

  onGenerate() {
    this.setData({ generating: true })
    api
      .generatePlan()
      .then((plan) => {
        this.setData({
          generating: false,
          missing: false,
          plan,
          sections: buildSections(plan),
          stageItems: buildStageItems(plan),
          statusLabel: L.label(L.PLAN_STATUS, plan.status),
          statusClass: PLAN_STATUS_CLASS[plan.status] || 'tag-gray',
          confirmLabel: L.label(L.CONFIRMATION, plan.confirmation),
          confirmHint:
            plan.confirmation === 'PENDING'
              ? '计划为草稿，须经医护人员确认后方可生成任务与参与评估'
              : plan.confirmation === 'REJECTED'
                ? '该版本已被驳回并归档，系统已自动重生成新草稿'
                : '',
          validToText: fmtDate(plan.validTo),
        })
        wx.showToast({ title: '计划已生成', icon: 'success', duration: 1800 })
      })
      .catch((err) => {
        this.setData({ generating: false })
        wx.showToast({ title: (err && err.message) || '生成失败', icon: 'none', duration: 2500 })
      })
  },

  toggleSection(e) {
    const key = e.currentTarget.dataset.key
    const sections = this.data.sections.map((s) =>
      s.key === key ? Object.assign({}, s, { expanded: !s.expanded }) : s,
    )
    this.setData({ sections })
  },

  onPullDownRefresh() {
    this.load()
    wx.stopPullDownRefresh()
  },
})
