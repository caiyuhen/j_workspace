/** 统一请求封装：注入 JWT、解包 {code,message,data}、401 清登录态。 */

function baseUrl() {
  return getApp().globalData.baseUrl
}

function clearAuth() {
  const app = getApp()
  app.globalData.token = ''
  app.globalData.patientId = null
  app.globalData.patientName = ''
  wx.removeStorageSync('token')
  wx.removeStorageSync('patientId')
  wx.removeStorageSync('patientName')
}

function request(options) {
  const { url, method = 'GET', data, header = {} } = options
  const token = getApp().globalData.token
  return new Promise((resolve, reject) => {
    wx.request({
      url: baseUrl() + url,
      method,
      data,
      header: Object.assign(
        { 'Content-Type': 'application/json' },
        token ? { Authorization: 'Bearer ' + token } : {},
        header,
      ),
      success(res) {
        if (res.statusCode === 401) {
          clearAuth()
          wx.reLaunch({ url: '/pages/login/login' })
          reject(new Error('登录已失效，请重新登录'))
          return
        }
        const body = res.data
        if (body && body.code === 0) {
          resolve(body.data)
          return
        }
        reject(
          new Error(
            (body && (body.message || body.detail)) || '请求失败（HTTP ' + res.statusCode + '）',
          ),
        )
      },
      fail(err) {
        reject(new Error((err && err.errMsg) || '网络异常，请检查后端服务是否启动'))
      },
    })
  })
}

/** 未登录则跳登录页；返回是否已登录。 */
function requireLogin() {
  if (!getApp().globalData.token) {
    wx.reLaunch({ url: '/pages/login/login' })
    return false
  }
  return true
}

function toastError(err) {
  wx.showToast({ title: (err && err.message) || '操作失败', icon: 'none', duration: 2500 })
}

module.exports = { request, requireLogin, clearAuth, toastError, baseUrl }
