<Slide width={1280} height={720} style={{ display: 'flex', flexDirection: 'column', padding: '40px 64px', background: '#FFFFFF' }}>
  <Box style={{ display: 'flex', flexDirection: 'row', alignItems: 'center', gap: '12px' }}>
    <Box style={{ width: '4px', height: '32px', background: '#06B6D4', borderRadius: '2px' }} />
    <Text style={{ fontSize: '32px', color: '#1E3A5F', fontWeight: 'bold' }}>竞品全景与差异化</Text>
  </Box>
  <Box style={{ width: '100%', height: '2px', background: 'linear-gradient(90deg, #3B82F6, #06B6D4)', marginTop: '8px' }} />
  <Box style={{ display: 'flex', flexDirection: 'row', gap: '24px', marginTop: '24px', flex: 1 }}>
    <Box style={{ display: 'flex', flexDirection: 'column', width: '55%' }}>
      <Text style={{ fontSize: '16px', color: '#1E3A5F', fontWeight: '600', marginBottom: '12px' }}>竞品功能对比矩阵（18维度）</Text>
      <Table
        style={{ width: 620, height: 400 }}
        cells={[
          ['功能维度', 'Hook+Loop', '卫宁', '讯飞', '森亿', '百度', 'Elicit', 'Veeva'],
          ['事件驱动(Hook)', 'YES', '-', '-', '-', '-', '-', '-'],
          ['多轮推理(Loop)', 'YES', '-', 'PART', 'PART', 'PART', '-', '-'],
          ['200+模型路由', 'YES', 'YES', '-', 'PART', '-', '-', '-'],
          ['科研全流程覆盖', '8/8', '-', '-', '-', '-', '2/8', '2.5/8'],
          ['EMR撰写辅助', 'YES', 'PART', 'PART', 'YES', 'PART', '-', '-'],
          ['EMR质控检查', 'YES', 'PART', 'PART', 'YES', 'PART', '-', '-'],
          ['医疗知识图谱', 'YES', 'PART', 'YES', 'YES', 'YES', '-', '-'],
          ['私有化部署', 'YES', 'YES', 'YES', 'YES', 'PART', '-', 'PART'],
          ['医保对接', 'YES', 'PART', 'PART', '-', '-', '-', '-'],
        ]}
        defaultTextStyle={{ fontSize: 12, color: '#1E3A5F' }}
        defaultCellStyle={{ border: { left: { width: 1, color: '#E2E8F0' }, right: { width: 1, color: '#E2E8F0' }, top: { width: 1, color: '#E2E8F0' }, bottom: { width: 1, color: '#E2E8F0' } } }}
      />
    </Box>
    <Box style={{ display: 'flex', flexDirection: 'column', width: '45%', gap: '12px' }}>
      <Text style={{ fontSize: '16px', color: '#1E3A5F', fontWeight: '600' }}>5项核心差异化优势</Text>
      <Box style={{ padding: '14px 16px', background: '#F1F5F9', borderRadius: '10px', borderLeft: '4px solid #06B6D4' }}>
        <Text style={{ fontSize: '13px', color: '#1E3A5F', fontWeight: 'bold' }}>D1 · Hook事件驱动</Text>
        <Text style={{ fontSize: '12px', color: '#64748B', marginTop: '4px' }}>唯一具备医疗事件驱动主动感知能力</Text>
      </Box>
      <Box style={{ padding: '14px 16px', background: '#F1F5F9', borderRadius: '10px', borderLeft: '4px solid #3B82F6' }}>
        <Text style={{ fontSize: '13px', color: '#1E3A5F', fontWeight: 'bold' }}>D2 · Loop多轮推理</Text>
        <Text style={{ fontSize: '12px', color: '#64748B', marginTop: '4px' }}>复杂医疗任务自主执行，非单轮工具</Text>
      </Box>
      <Box style={{ padding: '14px 16px', background: '#F1F5F9', borderRadius: '10px', borderLeft: '4px solid #06B6D4' }}>
        <Text style={{ fontSize: '13px', color: '#1E3A5F', fontWeight: 'bold' }}>D3 · 科研全流程Agent串联</Text>
        <Text style={{ fontSize: '12px', color: '#64748B', marginTop: '4px' }}>唯一覆盖8环节，竞品最高3.5/8</Text>
      </Box>
      <Box style={{ padding: '14px 16px', background: '#F1F5F9', borderRadius: '10px', borderLeft: '4px solid #3B82F6' }}>
        <Text style={{ fontSize: '13px', color: '#1E3A5F', fontWeight: 'bold' }}>D4 · 自进化医疗技能系统</Text>
        <Text style={{ fontSize: '12px', color: '#64748B', marginTop: '4px' }}>从临床实践自动沉淀技能</Text>
      </Box>
      <Box style={{ padding: '14px 16px', background: '#F1F5F9', borderRadius: '10px', borderLeft: '4px solid #06B6D4' }}>
        <Text style={{ fontSize: '13px', color: '#1E3A5F', fontWeight: 'bold' }}>D5 · 200+模型路由+MCP技能市场</Text>
        <Text style={{ fontSize: '12px', color: '#64748B', marginTop: '4px' }}>竞品均为封闭系统，无开放生态</Text>
      </Box>
    </Box>
  </Box>
</Slide>
