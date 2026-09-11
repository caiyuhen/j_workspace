// 医疗 AI-Agent 产品战略 PPT - 主入口
// 渲染所有页面生成完整 PPT

import Cover from './pages/slide_01_cover.jsx'
import Catalog from './pages/slide_02_catalog.jsx'
import Positioning from './pages/slide_03_positioning.jsx'
import Goals from './pages/slide_04_goals.jsx'
import Painpoints from './pages/slide_05_painpoints.jsx'
import Competitive from './pages/slide_06_competitive.jsx'
import SWOT from './pages/slide_06_swot.jsx'
import Architecture from './pages/slide_07_architecture.jsx'
import ResearchWorkflow from './pages/slide_08_research_workflow.jsx'
import SystemArch from './pages/slide_07b_system_arch.jsx'
import Modules from './pages/slide_08b_modules.jsx'
import Scenarios from './pages/slide_09_scenarios.jsx'
import Market from './pages/slide_10_market.jsx'
import Monetization from './pages/slide_11_monetization.jsx'
import Customers from './pages/slide_11b_customers.jsx'
import Requirements from './pages/slide_12_requirements.jsx'
import Roadmap from './pages/slide_13_roadmap.jsx'
import Actions from './pages/slide_14_actions.jsx'
import Ending from './pages/slide_15_ending.jsx'

// 按顺序组合所有页面
export default [
  <Cover />,    // P1: 封面
  <Catalog />,  // P2: 目录
  <Positioning />, // P3: 产品定位
  <Goals />,    // P4: 三大目标
  <Painpoints />, // P5: 行业痛点
  <Competitive />, // P6: 竞品全景
  <SWOT />,     // P6b: SWOT 分析（新增）
  <Architecture />, // P7: Hook+Loop 架构
  <ResearchWorkflow />, // P8: 科研工作流
  <SystemArch />, // P7b: 系统架构（补充）
  <Modules />,  // P8b: 功能模块（补充）
  <Scenarios />, // P9: 使用场景
  <Market />,   // P10: 市场数据
  <Monetization />, // P11: 变现策略
  <Customers />, // P11b: 目标客户（补充）
  <Requirements />, // P12: 需求池
  <Roadmap />,  // P13: 开发路线图
  <Actions />,  // P14: 关键行动项
  <Ending />,   // P15: 结束页
]
