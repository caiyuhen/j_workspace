const echarts = require('../../components/ec-canvas/echarts')
const api = require('../../utils/api')
const { requireLogin } = require('../../utils/request')

const LEVEL_CLASS = { 优: 'tag-green', 良: 'tag-blue', 中: 'tag-orange', 差: 'tag-red' }

function fmtDateTime(iso) {
  if (!iso) return '-'
  return String(iso).replace('T', ' ').slice(0, 16)
}

Page({
  data: {
    loading: true,
    history: [],
    historyLabels: [],
    historyIndex: 0,
    assessment: null,
    dims: [],
    levelClass: 'tag-gray',
    timeText: '-',
    hasChart: false,
    ecRadar: { lazyLoad: true },
    ecCompletion: { lazyLoad: true },
    ecTrend: { lazyLoad: true },
  },

  onLoad() {
    this.charts = {}
  },

  onShow() {
    if (!requireLogin()) return
    this.loadHistory(true)
  },

  loadHistory(autoChart) {
    this.setData({ loading: true })
    api
      .fetchAssessHistory(20)
      .then((rows) => {
        const history = rows || []
        const historyLabels = history.map((r) => fmtDateTime(r.generatedAt))
        this.setData({ history, historyLabels, loading: false })
        if (history.length) {
          if (autoChart) this.loadChart(history[0].id, 0)
        } else {
          this.setData({ assessment: null, dims: [], hasChart: false })
        }
      })
      .catch((err) => {
        this.setData({ loading: false })
        wx.showToast({ title: (err && err.message) || '加载失败', icon: 'none', duration: 2500 })
      })
  },

  onSelectHistory(e) {
    const index = Number(e.detail.value)
    this.setData({ historyIndex: index })
    const item = this.data.history[index]
    if (item) this.loadChart(item.id, index)
  },

  onEvaluate() {
    wx.showLoading({ title: '评估中', mask: true })
    api
      .evaluate('weekly')
      .then((a) => {
        wx.hideLoading()
        wx.showToast({ title: '评估完成', icon: 'success' })
        this.loadHistory(false)
        this.loadChart(a.id, 0)
      })
      .catch((err) => {
        wx.hideLoading()
        wx.showToast({
          title: (err && err.message) || '评估失败',
          icon: 'none',
          duration: 2500,
        })
      })
  },

  loadChart(id, index) {
    wx.showLoading({ title: '加载图表', mask: true })
    api
      .fetchAssessChart(id)
      .then((bundle) => {
        wx.hideLoading()
        const a = bundle.assessment || {}
        const dims = (a.dimensions || []).map((d) => ({
          name: d.dimension,
          score: d.score,
          weight: d.weight,
          ratio: (d.completed || 0) + '/' + (d.total || 0),
          detail: d.detail,
        }))
        this.setData(
          {
            assessment: a,
            dims,
            levelClass: LEVEL_CLASS[a.level] || 'tag-gray',
            timeText: fmtDateTime(a.generatedAt),
            historyIndex: index,
            hasChart: true,
          },
          () => {
            wx.nextTick(() => {
              this.renderChart('radar', '#radar', bundle.charts.radar)
              this.renderChart('completion', '#completion', bundle.charts.completion)
              this.renderChart('trend', '#trend', bundle.charts.trend)
            })
          },
        )
      })
      .catch((err) => {
        wx.hideLoading()
        wx.showToast({ title: (err && err.message) || '加载失败', icon: 'none', duration: 2500 })
      })
  },

  renderChart(key, selector, option) {
    if (!option) return
    if (this.charts[key]) {
      this.charts[key].setOption(option, true)
      return
    }
    const comp = this.selectComponent(selector)
    if (!comp) return
    comp.init((canvas, width, height, dpr) => {
      const chart = echarts.init(canvas, null, { width, height, devicePixelRatio: dpr })
      chart.setOption(option)
      this.charts[key] = chart
      return chart
    })
  },

  onUnload() {
    Object.keys(this.charts || {}).forEach((k) => {
      const c = this.charts[k]
      if (c) c.dispose()
    })
    this.charts = {}
  },
})
