<Slide width={1280} height={720} style={{ display: 'flex', flexDirection: 'column', padding: '40px 64px', background: '#FFFFFF' }}>
  <Box style={{ display: 'flex', flexDirection: 'row', alignItems: 'center', gap: '12px' }}>
    <Box style={{ width: '4px', height: '32px', background: '#06B6D4', borderRadius: '2px' }} />
    <Text style={{ fontSize: '32px', color: '#1E3A5F', fontWeight: 'bold' }}>Hook+Loop 双引擎架构</Text>
  </Box>
  <Box style={{ width: '100%', height: '2px', background: 'linear-gradient(90deg, #3B82F6, #06B6D4)', marginTop: '8px' }} />
  <Box style={{ display: 'flex', flexDirection: 'row', gap: '20px', marginTop: '20px', flex: 1 }}>
    <Box style={{ display: 'flex', flexDirection: 'column', width: '55%', gap: '8px' }}>
      <Box style={{ padding: '10px 16px', background: '#1E3A5F', borderRadius: '8px' }}>
        <Text style={{ fontSize: '13px', color: '#06B6D4', fontWeight: 'bold' }}>横切层 · 安全合规</Text>
        <Text style={{ fontSize: '11px', color: '#FFFFFF', marginTop: '2px' }}>数据脱敏 · 审计日志 · 权限控制 · 等保2.0/HIPAA/GxP</Text>
      </Box>
      <Box style={{ display: 'flex', flexDirection: 'row', gap: '8px' }}>
        <Box style={{ flex: 1, padding: '12px', background: '#3B82F6', borderRadius: '8px' }}>
          <Text style={{ fontSize: '14px', color: '#FFFFFF', fontWeight: 'bold' }}>Hook 引擎</Text>
          <Text style={{ fontSize: '11px', color: 'rgba(255,255,255,0.8)', marginTop: '6px' }}>事件总线</Text>
          <Text style={{ fontSize: '11px', color: 'rgba(255,255,255,0.8)' }}>HIS/LIS/PACS/EMR</Text>
          <Text style={{ fontSize: '11px', color: 'rgba(255,255,255,0.8)', marginTop: '4px' }}>触发规则引擎</Text>
          <Text style={{ fontSize: '11px', color: 'rgba(255,255,255,0.8)' }}>条件/阈值/AI预测</Text>
          <Text style={{ fontSize: '11px', color: 'rgba(255,255,255,0.8)', marginTop: '4px' }}>Cron调度器</Text>
          <Text style={{ fontSize: '11px', color: 'rgba(255,255,255,0.8)' }}>自然语言定时任务</Text>
        </Box>
        <Box style={{ flex: 1, padding: '12px', background: '#06B6D4', borderRadius: '8px' }}>
          <Text style={{ fontSize: '14px', color: '#FFFFFF', fontWeight: 'bold' }}>Loop 引擎</Text>
          <Text style={{ fontSize: '11px', color: 'rgba(255,255,255,0.8)', marginTop: '6px' }}>感知 Perceive</Text>
          <Text style={{ fontSize: '11px', color: 'rgba(255,255,255,0.6)' }}>↓</Text>
          <Text style={{ fontSize: '11px', color: 'rgba(255,255,255,0.8)' }}>推理 Reason</Text>
          <Text style={{ fontSize: '11px', color: 'rgba(255,255,255,0.6)' }}>↓</Text>
          <Text style={{ fontSize: '11px', color: 'rgba(255,255,255,0.8)' }}>决策 Decide</Text>
          <Text style={{ fontSize: '11px', color: 'rgba(255,255,255,0.6)' }}>↓</Text>
          <Text style={{ fontSize: '11px', color: 'rgba(255,255,255,0.8)' }}>执行 Act → 反馈</Text>
        </Box>
      </Box>
      <Box style={{ display: 'flex', flexDirection: 'row', gap: '8px' }}>
        <Box style={{ flex: 1, padding: '8px 12px', background: '#F1F5F9', borderRadius: '6px' }}>
          <Text style={{ fontSize: '12px', color: '#1E3A5F', fontWeight: '600' }}>执行层</Text>
          <Text style={{ fontSize: '11px', color: '#64748B' }}>沙盒 · 子Agent · 代码执行</Text>
        </Box>
        <Box style={{ flex: 1, padding: '8px 12px', background: '#F1F5F9', borderRadius: '6px' }}>
          <Text style={{ fontSize: '12px', color: '#1E3A5F', fontWeight: '600' }}>工具层</Text>
          <Text style={{ fontSize: '11px', color: '#64748B' }}>临床/科研/管理/患者 · MCP</Text>
        </Box>
      </Box>
      <Box style={{ display: 'flex', flexDirection: 'row', gap: '8px' }}>
        <Box style={{ flex: 1, padding: '8px 12px', background: '#F1F5F9', borderRadius: '6px' }}>
          <Text style={{ fontSize: '12px', color: '#1E3A5F', fontWeight: '600' }}>数据层</Text>
          <Text style={{ fontSize: '11px', color: '#64748B' }}>知识图谱 · 四层记忆 · CDISC</Text>
        </Box>
        <Box style={{ flex: 1, padding: '8px 12px', background: '#F1F5F9', borderRadius: '6px' }}>
          <Text style={{ fontSize: '12px', color: '#1E3A5F', fontWeight: '600' }}>接入层</Text>
          <Text style={{ fontSize: '11px', color: '#64748B' }}>HIS/EMR · APP · BI · API</Text>
        </Box>
      </Box>
    </Box>
    <Box style={{ display: 'flex', flexDirection: 'column', width: '45%', gap: '12px', justifyContent: 'center' }}>
      <Box style={{ padding: '16px', background: '#1E3A5F', borderRadius: '12px' }}>
        <FAIcon name="bolt" fill="#06B6D4" width={28} height={28} />
        <Text style={{ fontSize: '15px', color: '#FFFFFF', fontWeight: 'bold', marginTop: '8px' }}>Hook = 感知神经系统</Text>
        <Text style={{ fontSize: '13px', color: 'rgba(255,255,255,0.7)', marginTop: '6px', lineHeight: '1.5' }}>监听HIS/LIS/PACS/EMR事件，自动触发Agent处理流程。所有竞品均为"请求-响应"模式</Text>
      </Box>
      <Box style={{ padding: '16px', background: '#3B82F6', borderRadius: '12px' }}>
        <FAIcon name="brain" fill="#FFFFFF" width={28} height={28} />
        <Text style={{ fontSize: '15px', color: '#FFFFFF', fontWeight: 'bold', marginTop: '8px' }}>Loop = 医疗大脑</Text>
        <Text style={{ fontSize: '13px', color: 'rgba(255,255,255,0.8)', marginTop: '6px', lineHeight: '1.5' }}>感知→推理→决策→执行→反馈五步闭环。200+模型路由按任务复杂度智能选模型</Text>
      </Box>
      <Box style={{ padding: '16px', background: '#06B6D4', borderRadius: '12px' }}>
        <FAIcon name="layer-group" fill="#FFFFFF" width={28} height={28} />
        <Text style={{ fontSize: '15px', color: '#FFFFFF', fontWeight: 'bold', marginTop: '8px' }}>三层技能体系</Text>
        <Text style={{ fontSize: '13px', color: 'rgba(255,255,255,0.8)', marginTop: '6px', lineHeight: '1.5' }}>基础层(通用医疗) + 专科层(科室知识包) + 机构层(定制工作流)</Text>
      </Box>
    </Box>
  </Box>
</Slide>
