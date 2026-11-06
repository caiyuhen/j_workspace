/** 后端英文枚举码 → 中文展示文案。 */

export const PLAN_STATUS: Record<string, string> = {
  DRAFT: '草稿',
  CONFIRMED: '已确认',
  ACTIVE: '生效中',
  ARCHIVED: '已归档',
}

export const CONFIRMATION: Record<string, string> = {
  PENDING: '待医护确认',
  CONFIRMED: '已确认',
  REJECTED: '已驳回',
}

export const PLAN_STATUS_COLOR: Record<string, string> = {
  DRAFT: 'default',
  CONFIRMED: 'blue',
  ACTIVE: 'green',
  ARCHIVED: 'red',
}

export const PHASE: Record<string, string> = {
  SHORT_TERM: '短期',
  MID_SHORT_TERM: '中短期',
  MID_LONG_TERM: '中远期',
  LONG_TERM: '长期',
}

export const GOAL_TYPE: Record<string, string> = {
  BEHAVIORAL: '行为型',
  MEASURABLE: '指标型',
  SCREENING: '筛查型',
}

export const TASK_STATUS: Record<string, string> = {
  PENDING: '待完成',
  DONE: '已完成',
  EXPIRED: '已过期',
}

export const TASK_STATUS_COLOR: Record<string, string> = {
  PENDING: 'processing',
  DONE: 'success',
  EXPIRED: 'error',
}

export const LEVEL_COLOR: Record<string, string> = {
  优: 'green',
  良: 'blue',
  中: 'orange',
  差: 'red',
}

/** 七维固定顺序（与后端 DIMENSIONS 一致） */
export const DIMENSION_ORDER = [
  '血糖',
  '血压',
  '体重BMI',
  '用药依从',
  '运动',
  '饮食',
  '心理作息',
]

export const dictLabel = (map: Record<string, string>, code?: string | null) =>
  (code && map[code]) || code || '-'
