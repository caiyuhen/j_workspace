/** 与后端 to_summary/to_detail/to_dict 输出对齐的类型定义。 */

/** 统一响应包络 */
export interface Envelope<T> {
  code: number
  message: string
  data: T
}

/** 登录 */
export interface LoginResult {
  token: string
  patientId: number
  oohPatientId: number
  name: string | null
  diseases: string[]
}

/** 疾病目录（决定评估维度集） */
export interface DiseaseOption {
  code: string
  name: string
  dimensions: string[]
}

export interface DiseaseCatalog {
  baseDimensions: string[]
  diseases: DiseaseOption[]
}

// ---------- 计划 ----------

export interface BaselineMetric {
  id: number
  code: string | null
  name: string | null
  value: unknown
  unit: string | null
  referenceRangeLow: number | null
  referenceRangeUp: number | null
  status: string | null
  systolic: number | null
  diastolic: number | null
}

export interface Diagnosis {
  id: number
  disease: string
  detail: string | null
}

export interface Lifestyle {
  id: number
  category: string
  finding: string | null
  issue: string | null
}

export interface GoalTarget {
  metric: string
  code: string | null
  operator: string | null
  value: unknown
  unit: string | null
}

export interface Goal {
  id: number
  goalCode: string | null
  phase: string
  period: string | null
  type: string
  category: string | null
  description: string | null
  targets: GoalTarget[]
}

export interface NutritionRule {
  id: number
  item: string
  rule: string | null
  operator: string | null
  value: unknown
  unit: string | null
}

export interface ExerciseItem {
  id: number
  module: string | null
  type: string | null
  timing: string | null
  frequency: string | null
  durationMin: number | null
  splitOption: string | null
}

export interface PredictiveIntervention {
  id: number
  type: string
  action: string | null
}

/** LOOP 校验追溯：每次「生成 → 校验」尝试的问题清单 */
export interface ValidationEntry {
  attempt: number
  issues: string[]
}

export interface StageEntry {
  stage: string
  attempt: number
  status: string
  issues: string[]
  summary?: Record<string, unknown>
}

export interface PlanDetail {
  id: number
  patientId: number
  oohPatientId: number | null
  studioId: string | number | null
  title: string
  status: string
  confirmation: string
  note: string | null
  recentTrend: string | null
  riskIdentification: unknown
  diseaseIntervention: unknown
  psychologyRoutine: unknown
  trackingAdjustment: unknown
  validFrom: string | null
  validTo: string | null
  oohPlanId: number | null
  createTime: string | null
  baselineMetrics: BaselineMetric[]
  diagnoses: Diagnosis[]
  lifestyle: Lifestyle[]
  goals: Goal[]
  nutritionRules: NutritionRule[]
  exercisePlan: ExerciseItem[]
  predictiveIntervention: PredictiveIntervention[]
  planContent: unknown
  validationLog: ValidationEntry[]
  stageLog: StageEntry[]
}

// ---------- 任务 ----------

export type TaskStatus = 'PENDING' | 'DONE' | 'EXPIRED'

export interface TaskItem {
  id: number
  taskCode: string
  category: string
  title: string
  content: string | null
  phase: string
  frequency: string | null
  target: unknown
  isMust: boolean
  status: TaskStatus
  dueAt: string | null
}

export interface TaskListResult {
  needGenerate: boolean
  tasks: TaskItem[]
  /** 无「已确认计划」时的阻塞标记 */
  blocked?: boolean
  /** PLAN_PENDING_CONFIRMATION / NO_PLAN */
  reason?: string
  planId?: number | null
  planConfirmation?: string | null
}

export interface CompleteResult {
  id: number
  taskId: number
  completedAt: string | null
  value: number | null
}

// ---------- 评估 ----------

export interface Dimension {
  dimension: string
  score: number
  weight: number
  total: number
  completed: number
  detail: string
}

export interface Assessment {
  id: number
  patientId: number
  planId: number | null
  period: string
  dimensions: Dimension[]
  totalScore: number
  level: string
  generatedAt: string | null
}

/** ECharts option（结构由后端 ChartService 输出，前端直接透传） */
export type EChartsOption = Record<string, unknown>

export interface ChartBundle {
  assessment: Assessment
  charts: {
    radar: EChartsOption
    completion: EChartsOption
    trend: EChartsOption
  }
}

// ---------- 附件 ----------

export interface UploadResult {
  id: number
  fileName: string
  filePath: string
  ragReady: boolean
  ragMeta: unknown
}

// ---------- 提示词 ----------

export interface PromptScene {
  scene: string
  content: string
}

export interface PromptRow {
  id: number
  scene: string
  name: string | null
  content: string
  version: number
  isActive: boolean
  status: string
  note: string | null
}

// ---------- SSE 事件 ----------

export interface StartEvent {
  conversationId: number
}

export interface DoneEvent {
  content: string
  steps: number
  flags?: Record<string, unknown>
  truncated?: boolean
}

export interface SseHandlers {
  onStart?: (data: StartEvent) => void
  onToken?: (data: { content: string }) => void
  onToolCall?: (data: { tool: string; args: Record<string, unknown> }) => void
  onToolResult?: (data: { tool: string; result: unknown }) => void
  onDone?: (data: DoneEvent) => void
  onError?: (data: { message: string; fallback?: boolean; tool?: string }) => void
}
