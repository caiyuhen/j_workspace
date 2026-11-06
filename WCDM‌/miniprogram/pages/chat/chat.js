const { streamChat } = require('../../utils/sse')
const { requireLogin } = require('../../utils/request')
const api = require('../../utils/api')

Page({
  data: {
    messages: [],
    input: '',
    sending: false,
    scrollTo: '',
    conversationId: null,
  },

  onLoad() {
    this.msgList = []
  },

  onShow() {
    requireLogin()
  },

  onInput(e) {
    this.setData({ input: e.detail.value })
  },

  scrollBottom() {
    const idx = this.msgList.length - 1
    if (idx >= 0) this.setData({ scrollTo: 'msg-' + idx })
  },

  push(msg) {
    this.msgList.push(msg)
    this.setData({ messages: this.msgList })
    this.scrollBottom()
  },

  patch(idx, fields) {
    Object.assign(this.msgList[idx], fields)
    const data = {}
    Object.keys(fields).forEach((k) => {
      data['messages[' + idx + '].' + k] = fields[k]
    })
    this.setData(data)
  },

  onSend() {
    if (!requireLogin()) return
    const text = (this.data.input || '').trim()
    if (!text || this.data.sending) return

    this.push({ id: 'u' + Date.now(), role: 'user', content: text })
    this.setData({ input: '', sending: true })

    let assistantIdx = -1
    const ensureAssistant = () => {
      if (assistantIdx < 0) {
        this.push({ id: 'a' + Date.now(), role: 'assistant', content: '' })
        assistantIdx = this.msgList.length - 1
      }
      return assistantIdx
    }

    streamChat(
      { message: text, conversationId: this.data.conversationId },
      {
        onStart: (d) => {
          if (d && d.conversationId) this.setData({ conversationId: d.conversationId })
        },
        onToken: (d) => {
          const i = ensureAssistant()
          this.patch(i, { content: (this.msgList[i].content || '') + (d.content || '') })
          this.scrollBottom()
        },
        onToolCall: (d) => {
          this.push({
            id: 't' + Date.now(),
            role: 'tool',
            tool: d.tool,
            argsText: JSON.stringify(d.args || {}, null, 2),
            resultText: '',
          })
          assistantIdx = -1
        },
        onToolResult: (d) => {
          for (let i = this.msgList.length - 1; i >= 0; i -= 1) {
            const m = this.msgList[i]
            if (m.role === 'tool' && m.tool === d.tool && !m.resultText) {
              this.patch(i, {
                resultText: JSON.stringify(d.result == null ? {} : d.result, null, 2),
              })
              break
            }
          }
          this.scrollBottom()
        },
        onDone: (d) => {
          const i = ensureAssistant()
          if (!this.msgList[i].content) {
            this.patch(i, { content: '（本轮未返回文本内容，请重试或换个问法）' })
          }
          this.setData({ sending: false })
          if (d && d.truncated) {
            wx.showToast({ title: '回答可能不完整', icon: 'none' })
          }
        },
        onError: (d) => {
          this.setData({ sending: false })
          this.push({
            id: 'e' + Date.now(),
            role: 'error',
            content: (d && d.message) || '对话出错，请重试',
          })
        },
      },
    )
  },

  onChooseFile() {
    if (!requireLogin()) return
    wx.chooseMessageFile({
      count: 1,
      type: 'all',
      success: (res) => {
        const file = res.tempFiles && res.tempFiles[0]
        if (!file) return
        wx.showLoading({ title: '上传中', mask: true })
        api
          .uploadAttachment(file.path, this.data.conversationId)
          .then((d) => {
            wx.hideLoading()
            wx.showToast({
              title: d.ragReady ? '已上传并建索引' : '已上传',
              icon: 'success',
            })
            this.push({
              id: 'f' + Date.now(),
              role: 'system',
              content: '已上传附件：' + (d.fileName || file.name || '文件'),
            })
          })
          .catch((err) => {
            wx.hideLoading()
            wx.showToast({
              title: (err && err.message) || '上传失败',
              icon: 'none',
              duration: 2500,
            })
          })
      },
    })
  },
})
