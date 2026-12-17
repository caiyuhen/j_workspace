/** 后端 16 个 API 的类型化封装。 */
import { get, post, postForm } from './client'
import type {
  Assessment,
  ChartBundle,
  CompleteResult,
  DiseaseCatalog,
  LoginResult,
  PlanDetail,
  PromptRow,
  PromptScene,
  TaskItem,
  TaskListResult,
  UploadResult,
} from './types'

// ---------- 鉴权 ----------
export function login(
  phone: string,
  name?: string,
  oohPatientId?: number,
  diseases?: string[],
) {
  return post<LoginResult>('/api/auth/login', { phone, name, oohPatientId, diseases })
}

export const fetchDiseaseCatalog = () => get<DiseaseCatalog>('/api/auth/diseases')

// ---------- 计划 ----------
export const fetchLatestPlan = () => get<PlanDetail>('/api/plans/latest')
export const generatePlan = () => post<PlanDetail>('/api/plans/generate')
export const fetchPlanDetail = (id: number) => get<PlanDetail>(`/api/plans/${id}`)

// ---------- 任务 ----------
export const fetchTasks = () => get<TaskListResult>('/api/tasks')
export const generateTasks = () =>
  post<{ tasks: TaskItem[] }>('/api/tasks/generate')
export function completeTask(taskId: number, value?: number, feedback?: Record<string, unknown>) {
  return post<CompleteResult>(`/api/tasks/${taskId}/complete`, { value, feedback })
}

// ---------- 评估 ----------
export const evaluate = (period = 'weekly') =>
  post<Assessment>(`/api/assess/evaluate?period=${encodeURIComponent(period)}`)
export const fetchAssessHistory = (limit = 20) =>
  get<Assessment[]>(`/api/assess/history?limit=${limit}`)
export const fetchAssessChart = (id: number) =>
  get<ChartBundle>(`/api/assess/${id}/chart`)

// ---------- 附件 ----------
export function uploadAttachment(file: File, conversationId?: number) {
  const form = new FormData()
  form.append('file', file)
  if (conversationId != null) form.append('conversationId', String(conversationId))
  return postForm<UploadResult>('/api/attachments/upload', form)
}

// ---------- 提示词 ----------
export const fetchPrompts = () => get<PromptScene[]>('/api/prompts')
export const optimizePrompt = (scene: string, feedback: string) =>
  post<PromptRow>(`/api/prompts/${encodeURIComponent(scene)}/optimize`, { feedback })
export const activatePrompt = (promptId: number) =>
  post<PromptRow>(`/api/prompts/${promptId}/activate`)
