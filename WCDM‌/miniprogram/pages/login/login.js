const api = require('../../utils/api')

Page({
  data: {
    phone: '13880005489',
    name: '测试患者80005489',
    oohPatientId: '80005489',
    diseaseOptions: [],
    baseDimensions: '',
    diseases: ['diabetes', 'hypertension'],
    loading: false,
  },

  onLoad() {
    if (getApp().globalData.token) {
      wx.reLaunch({ url: '/pages/chat/chat' })
      return
    }
    this.loadDiseases()
  },

  loadDiseases() {
    api
      .fetchDiseaseCatalog()
      .then((d) => {
        this.setData({
          baseDimensions: (d.baseDimensions || []).join('、'),
          diseaseOptions: (d.diseases || []).map((it) => ({
            code: it.code,
            name: it.name,
            hint: (it.dimensions || []).join('、'),
          })),
        })
      })
      .catch(() => {})
  },

  onPhone(e) {
    this.setData({ phone: e.detail.value })
  },

  onName(e) {
    this.setData({ name: e.detail.value })
  },

  onOohPatientId(e) {
    this.setData({ oohPatientId: e.detail.value })
  },

  onDiseaseChange(e) {
    this.setData({ diseases: e.detail.value || [] })
  },

  onLogin() {
    const phone = (this.data.phone || '').trim()
    if (phone.length < 6) {
      wx.showToast({ title: '请输入正确的手机号', icon: 'none' })
      return
    }
    const payload = { phone, diseases: this.data.diseases }
    const name = (this.data.name || '').trim()
    if (name) payload.name = name
    const oohPatientId = Number((this.data.oohPatientId || '').trim())
    if (Number.isFinite(oohPatientId) && oohPatientId > 0) {
      payload.oohPatientId = oohPatientId
    }

    this.setData({ loading: true })
    api
      .login(payload)
      .then((d) => {
        const app = getApp()
        app.globalData.token = d.token
        app.globalData.patientId = d.patientId
        app.globalData.patientName = d.name || ''
        app.globalData.patientDiseases = d.diseases || []
        wx.setStorageSync('token', d.token)
        wx.setStorageSync('patientId', d.patientId)
        wx.setStorageSync('patientName', d.name || '')
        wx.setStorageSync('patientDiseases', d.diseases || [])
        wx.reLaunch({ url: '/pages/chat/chat' })
      })
      .catch((err) => {
        wx.showToast({ title: (err && err.message) || '登录失败', icon: 'none', duration: 2500 })
      })
      .then(() => {
        this.setData({ loading: false })
      })
  },
})
