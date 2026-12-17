const api = require('../../utils/api')
const { requireLogin } = require('../../utils/request')
const L = require('../../utils/labels')

const FILTERS = [
  { key: 'ALL', text: '全部' },
  { key: 'PENDING', text: '待完成' },
  { key: 'DONE', text: '已完成' },
  { key: 'EXPIRED', text: '已过期' },
]

function fmtDate(iso) {
  if (!iso) return ''
  return String(iso).slice(0, 10)
}

function decorate(t) {
  return Object.assign({}, t, {
    statusLabel: L.label(L.TASK_STATUS, t.status),
    statusClass: L.TASK_STATUS_CLASS[t.status] || 'tag-gray',
    phaseLabel: L.label(L.PHASE, t.phase),
    dueText: fmtDate(t.dueAt),
  })
}

Page({
  data: {
    loading: true,
    filters: FILTERS,
    filter: 'ALL',
    needGenerate: false,
    blocked: false,
    blockedText: '',
    tasks: [],
    viewTasks: [],
    generating: false,
  },

  onShow() {
    if (!requireLogin()) return
    this.load()
  },

  load() {
    this.setData({ loading: true })
    api
      .fetchTasks()
      .then((d) => {
        const tasks = (d.tasks || []).map(decorate)
        const blocked = !!d.blocked
        this.setData(
          {
            loading: false,
            blocked,
            blockedText:
              d.reason === 'NO_PLAN'
                ? '尚无健康管理计划，请先到「计划」页生成计划并经医护确认'
                : '计划待医护确认，确认后方可生成任务与参与评估',
            needGenerate: !!d.needGenerate && !blocked,
            tasks,
          },
          () => this.applyFilter(),
        )
      })
      .catch((err) => {
        this.setData({ loading: false })
        wx.showToast({ title: (err && err.message) || '加载失败', icon: 'none', duration: 2500 })
      })
  },

  applyFilter() {
    const { tasks, filter } = this.data
    const viewTasks = filter === 'ALL' ? tasks : tasks.filter((t) => t.status === filter)
    this.setData({ viewTasks })
  },

  onFilter(e) {
    this.setData({ filter: e.currentTarget.dataset.key }, () => this.applyFilter())
  },

  onGenerate() {
    if (this.data.blocked) {
      wx.showToast({
        title: this.data.blockedText || '计划待医护确认',
        icon: 'none',
        duration: 2500,
      })
      return
    }
    this.setData({ generating: true })
    api
      .generateTasks()
      .then((d) => {
        wx.showToast({ title: '已生成 ' + ((d.tasks || []).length) + ' 条', icon: 'success' })
        this.load()
      })
      .catch((err) => {
        wx.showToast({ title: (err && err.message) || '生成失败', icon: 'none', duration: 2500 })
      })
      .then(() => this.setData({ generating: false }))
  },

  onComplete(e) {
    const id = e.currentTarget.dataset.id
    wx.showModal({
      title: '完成任务',
      editable: true,
      placeholderText: '可填写数值（选填），如血糖/体重',
      success: (res) => {
        if (!res.confirm) return
        const raw = (res.content || '').trim()
        let value = null
        if (raw !== '') {
          value = Number(raw)
          if (isNaN(value)) {
            wx.showToast({ title: '请输入数字', icon: 'none' })
            return
          }
        }
        wx.showLoading({ title: '提交中', mask: true })
        api
          .completeTask(id, value)
          .then(() => {
            wx.hideLoading()
            wx.showToast({ title: '已完成', icon: 'success' })
            this.load()
          })
          .catch((err) => {
            wx.hideLoading()
            wx.showToast({ title: (err && err.message) || '提交失败', icon: 'none' })
          })
      },
    })
  },

  onPullDownRefresh() {
    this.load()
    wx.stopPullDownRefresh()
  },
})
