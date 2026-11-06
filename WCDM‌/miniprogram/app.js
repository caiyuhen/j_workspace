App({
  globalData: {
    // 本地联调走 http://127.0.0.1:8000；正式环境替换为 HTTPS 域名
    baseUrl: 'http://127.0.0.1:8000',
    token: '',
    patientId: null,
    patientName: '',
    patientDiseases: [],
  },

  onLaunch() {
    this.globalData.token = wx.getStorageSync('token') || ''
    this.globalData.patientId = wx.getStorageSync('patientId') || null
    this.globalData.patientName = wx.getStorageSync('patientName') || ''
    this.globalData.patientDiseases = wx.getStorageSync('patientDiseases') || []
  },
})
