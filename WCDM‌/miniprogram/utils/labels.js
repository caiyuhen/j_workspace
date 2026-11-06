/** 后端英文枚举码 → 中文展示文案（与 PC 端 labels.ts 保持一致）。 */

const PLAN_STATUS = {
  DRAFT: '草稿',
  CONFIRMED: '已确认',
  ACTIVE: '生效中',
  ARCHIVED: '已归档',
}

const CONFIRMATION = {
  PENDING: '待医护确认',
  CONFIRMED: '已确认',
  REJECTED: '已驳回',
}

const PHASE = {
  SHORT_TERM: '短期',
  MID_SHORT_TERM: '中短期',
  MID_LONG_TERM: '中远期',
  LONG_TERM: '长期',
}

const GOAL_TYPE = {
  BEHAVIORAL: '行为型',
  MEASURABLE: '指标型',
  SCREENING: '筛查型',
}

const TASK_STATUS = {
  PENDING: '待完成',
  DONE: '已完成',
  EXPIRED: '已过期',
}

const TASK_STATUS_CLASS = {
  PENDING: 'tag-blue',
  DONE: 'tag-green',
  EXPIRED: 'tag-red',
}

function label(map, code) {
  if (!code) return '-'
  return map[code] || code
}

module.exports = {
  PLAN_STATUS,
  CONFIRMATION,
  PHASE,
  GOAL_TYPE,
  TASK_STATUS,
  TASK_STATUS_CLASS,
  label,
}
