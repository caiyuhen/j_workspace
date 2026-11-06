/** 登录态：token 与患者信息，持久化到 localStorage。 */
import { create } from 'zustand'
import { persist } from 'zustand/middleware'

export interface AuthState {
  token: string | null
  patientId: number | null
  oohPatientId: number | null
  name: string | null
  /** 建档时选择的疾病标签（决定评估维度集） */
  diseases: string[]
  setAuth: (payload: {
    token: string
    patientId: number
    oohPatientId: number
    name: string | null
    diseases: string[]
  }) => void
  logout: () => void
}

export const useAuthStore = create<AuthState>()(
  persist(
    (set) => ({
      token: null,
      patientId: null,
      oohPatientId: null,
      name: null,
      diseases: [],
      setAuth: ({ token, patientId, oohPatientId, name, diseases }) =>
        set({ token, patientId, oohPatientId, name, diseases }),
      logout: () =>
        set({ token: null, patientId: null, oohPatientId: null, name: null, diseases: [] }),
    }),
    { name: 'wcdm-auth' },
  ),
)

/** 非 React 上下文读取 token（供 api 层使用）。 */
export const getToken = (): string | null => useAuthStore.getState().token

/** token 失效时统一清理。 */
export const clearAuth = (): void => useAuthStore.getState().logout()
