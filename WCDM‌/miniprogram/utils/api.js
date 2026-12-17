/** 后端 API 封装（与 PC 端 web/src/api/endpoints.ts 对齐）。 */
const { request, baseUrl, clearAuth } = require('./request')

function login(payload) {
  return request({ url: '/api/auth/login', method: 'POST', data: payload })
}

/** 疾病目录（决定评估维度集），无需登录。 */
function fetchDiseaseCatalog() {
  return request({ url: '/api/auth/diseases' })
}

function fetchLatestPlan() {
  return request({ url: '/api/plans/latest' })
}

function generatePlan() {
  return request({ url: '/api/plans/generate', method: 'POST' })
}

function fetchPlanDetail(id) {
  return request({ url: '/api/plans/' + id })
}

function fetchTasks() {
  return request({ url: '/api/tasks' })
}

function generateTasks() {
  return request({ url: '/api/tasks/generate', method: 'POST' })
}

function completeTask(taskId, value, feedback) {
  return request({
    url: '/api/tasks/' + taskId + '/complete',
    method: 'POST',
    data: { value: value == null ? null : value, feedback: feedback || null },
  })
}

function evaluate(period) {
  return request({
    url: '/api/assess/evaluate?period=' + encodeURIComponent(period || 'weekly'),
    method: 'POST',
  })
}

function fetchAssessHistory(limit) {
  return request({ url: '/api/assess/history?limit=' + (limit || 20) })
}

function fetchAssessChart(id) {
  return request({ url: '/api/assess/' + id + '/chart' })
}

/** 附件上传：wx.uploadFile（multipart/form-data）。 */
function uploadAttachment(filePath, conversationId) {
  const token = getApp().globalData.token
  const formData = {}
  if (conversationId != null) formData.conversationId = String(conversationId)
  return new Promise((resolve, reject) => {
    wx.uploadFile({
      url: baseUrl() + '/api/attachments/upload',
      filePath: filePath,
      name: 'file',
      formData: formData,
      header: token ? { Authorization: 'Bearer ' + token } : {},
      success(res) {
        if (res.statusCode === 401) {
          clearAuth()
          wx.reLaunch({ url: '/pages/login/login' })
          reject(new Error('登录已失效，请重新登录'))
          return
        }
        let body
        try {
          body = JSON.parse(res.data)
        } catch (e) {
          reject(new Error('上传响应解析失败'))
          return
        }
        if (body && body.code === 0) resolve(body.data)
        else reject(new Error((body && body.message) || '上传失败'))
      },
      fail(err) {
        reject(new Error((err && err.errMsg) || '上传失败'))
      },
    })
  })
}

module.exports = {
  login,
  fetchDiseaseCatalog,
  fetchLatestPlan,
  generatePlan,
  fetchPlanDetail,
  fetchTasks,
  generateTasks,
  completeTask,
  evaluate,
  fetchAssessHistory,
  fetchAssessChart,
  uploadAttachment,
}
