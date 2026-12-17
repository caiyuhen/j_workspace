import { LockOutlined, MobileOutlined, RobotOutlined } from '@ant-design/icons'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Button, Card, Form, Input, message, Select, Typography } from 'antd'
import { useEffect } from 'react'
import { useNavigate } from 'react-router-dom'

import { fetchDiseaseCatalog, login } from '../api/endpoints'
import { useAuthStore } from '../store/auth'

interface LoginForm {
  phone: string
  name?: string
  oohPatientId?: number
  diseases?: string[]
}

export default function LoginPage() {
  const navigate = useNavigate()
  const { token, setAuth } = useAuthStore()

  useEffect(() => {
    if (token) navigate('/chat', { replace: true })
  }, [token, navigate])

  const { data: catalog } = useQuery({
    queryKey: ['disease-catalog'],
    queryFn: fetchDiseaseCatalog,
    staleTime: Infinity,
  })

  const mutation = useMutation({
    mutationFn: (values: LoginForm) => {
      const raw = values.oohPatientId as unknown
      const oohId =
        raw === undefined || raw === null || raw === '' ? undefined : Number(raw)
      return login(values.phone, values.name || undefined, oohId, values.diseases || [])
    },
    onSuccess: (data) => {
      setAuth(data)
      message.success('登录成功')
      navigate('/chat', { replace: true })
    },
    onError: (err: Error) => message.error(err.message),
  })

  return (
    <div
      style={{
        height: '100vh',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        background: 'linear-gradient(135deg,#e6f4ff 0%,#f5f7fa 60%)',
      }}
    >
      <Card style={{ width: 400 }} styles={{ body: { padding: 32 } }}>
        <div style={{ textAlign: 'center', marginBottom: 24 }}>
          <RobotOutlined style={{ fontSize: 40, color: '#1677ff' }} />
          <Typography.Title level={4} style={{ marginTop: 12, marginBottom: 4 }}>
            全病程健康管理 AI 助手
          </Typography.Title>
          <Typography.Text type="secondary">手机号登录，自动关联健康档案</Typography.Text>
        </div>

        <Form<LoginForm>
          layout="vertical"
          onFinish={(values) => mutation.mutate(values)}
          initialValues={{
            phone: '13880005489',
            name: '测试患者80005489',
            oohPatientId: 80005489,
            diseases: ['diabetes', 'hypertension'],
          }}
        >
          <Form.Item
            name="phone"
            label="手机号"
            rules={[
              { required: true, message: '请输入手机号' },
              { min: 6, max: 32, message: '手机号长度 6-32 位' },
            ]}
          >
            <Input prefix={<MobileOutlined />} placeholder="请输入手机号" size="large" />
          </Form.Item>

          <Form.Item name="name" label="姓名（可选）">
            <Input placeholder="用于展示" size="large" />
          </Form.Item>

          <Form.Item
            name="diseases"
            label="疾病类型（可多选）"
            extra={
              catalog
                ? `通用维度：${catalog.baseDimensions.join('、')}；选择疾病后叠加其专属维度`
                : undefined
            }
          >
            <Select
              mode="multiple"
              allowClear
              maxTagCount="responsive"
              placeholder="请选择疾病类型，决定评估维度"
              size="large"
              options={(catalog?.diseases ?? []).map((d) => ({
                label: `${d.name}（${d.dimensions.join('、')}）`,
                value: d.code,
              }))}
            />
          </Form.Item>

          <Form.Item name="oohPatientId" label="院外管理系统患者 ID（可选）">
            <Input prefix={<LockOutlined />} placeholder="留空则自动派生" size="large" />
          </Form.Item>

          <Button
            type="primary"
            htmlType="submit"
            size="large"
            block
            loading={mutation.isPending}
          >
            登录 / 注册
          </Button>
        </Form>

        <Typography.Paragraph
          type="secondary"
          style={{ fontSize: 12, textAlign: 'center', marginTop: 16, marginBottom: 0 }}
        >
          本内容仅供参考，不能替代专业医疗诊断
        </Typography.Paragraph>
      </Card>
    </div>
  )
}
