import {
  BarChartOutlined,
  CommentOutlined,
  FileTextOutlined,
  LogoutOutlined,
  ProfileOutlined,
  RobotOutlined,
  SettingOutlined,
} from '@ant-design/icons'
import { Avatar, Layout, Menu, Space, Tag, Typography } from 'antd'
import { Outlet, useLocation, useNavigate } from 'react-router-dom'

import { useAuthStore } from '../store/auth'

const { Header, Sider, Content } = Layout

const MENU = [
  { key: '/chat', icon: <CommentOutlined />, label: '对话助手' },
  { key: '/plan', icon: <FileTextOutlined />, label: '健康管理计划' },
  { key: '/tasks', icon: <ProfileOutlined />, label: '任务看板' },
  { key: '/dashboard', icon: <BarChartOutlined />, label: '评估看板' },
  { key: '/prompts', icon: <SettingOutlined />, label: '提示词管理' },
]

export default function AppLayout() {
  const navigate = useNavigate()
  const location = useLocation()
  const { name, patientId, oohPatientId, logout } = useAuthStore()

  const selected = MENU.find((m) => location.pathname.startsWith(m.key))?.key ?? '/chat'

  return (
    <Layout style={{ height: '100vh' }}>
      <Sider theme="dark" width={216} breakpoint="lg" collapsedWidth={64}>
        <div
          style={{
            height: 56,
            display: 'flex',
            alignItems: 'center',
            gap: 8,
            padding: '0 16px',
            color: '#fff',
            fontWeight: 600,
            fontSize: 15,
          }}
        >
          <RobotOutlined />
          全病程管理助手
        </div>
        <Menu
          theme="dark"
          mode="inline"
          selectedKeys={[selected]}
          items={MENU}
          onClick={({ key }) => navigate(key)}
        />
      </Sider>

      <Layout>
        <Header
          style={{
            background: '#fff',
            padding: '0 24px',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            borderBottom: '1px solid #f0f0f0',
          }}
        >
          <Typography.Text strong>AI 健康管理 · 患者端</Typography.Text>
          <Space size={12}>
            <Tag color="blue">OOH #{oohPatientId ?? '-'}</Tag>
            <Avatar size="small" style={{ background: '#1677ff' }}>
              {(name || '患')[0]}
            </Avatar>
            <Typography.Text>{name || `患者 ${patientId ?? ''}`}</Typography.Text>
            <a
              onClick={() => {
                logout()
                navigate('/login')
              }}
            >
              <LogoutOutlined /> 退出
            </a>
          </Space>
        </Header>

        <Content style={{ padding: 20, overflow: 'auto' }}>
          <Outlet />
        </Content>
      </Layout>
    </Layout>
  )
}
