<Slide width={1280} height={720} style={{ display: 'flex', flexDirection: 'column', padding: '40px 64px', background: '#FFFFFF' }}>
  <Box style={{ display: 'flex', flexDirection: 'row', alignItems: 'center', gap: '12px' }}>
    <Box style={{ width: '4px', height: '32px', background: '#06B6D4', borderRadius: '2px' }} />
    <Text style={{ fontSize: '32px', color: '#1E3A5F', fontWeight: 'bold' }}>需求池</Text>
    <Box style={{ marginLeft: '16px', padding: '4px 12px', background: '#3B82F6', borderRadius: '12px' }}>
      <Text style={{ fontSize: '14px', color: '#FFFFFF', fontWeight: '600' }}>34条 · 408人天</Text>
    </Box>
  </Box>
  <Box style={{ width: '100%', height: '2px', background: 'linear-gradient(90deg, #3B82F6, #06B6D4)', marginTop: '8px' }} />
  <Box style={{ display: 'flex', flexDirection: 'row', gap: '20px', marginTop: '24px', flex: 1 }}>
    <Box style={{ display: 'flex', flexDirection: 'column', width: '65%' }}>
      <Table
        style={{ width: 740, height: 420 }}
        cells={[
          ['编号', '需求名称', '优先级', '工作量', '科研覆盖'],
          ['R001', 'AI电子病历智能生成引擎', 'P0', '15人天', '-'],
          ['R002', '电子病历智能质控引擎', 'P0', '18人天', '-'],
          ['R003', '门诊智能预问诊系统', 'P0', '12人天', '-'],
          ['R004', '辅助诊断与鉴别诊断', 'P0', '15人天', '-'],
          ['R005', '急诊智能分诊系统', 'P0', '10人天', '-'],
          ['R007', '多数据库智能文献检索', 'P0', '14人天', '科研3'],
          ['R008', '论文深度阅读与数据提取', 'P0', '12人天', '科研4'],
          ['R009', '多篇文献横向对比', 'P0', '10人天', '科研5'],
          ['R010', '临床研究方案智能生成', 'P0', '16人天', '科研6+2'],
          ['R011', '样本量智能计算器', 'P0', '10人天', '科研7'],
          ['R012', 'API计费系统', 'P0', '10人天', '-'],
          ['R013-R025', 'SaaS/患者/管理/合规功能', 'P1', '163人天', '科研1/8-11'],
          ['R026-R034', '技能市场/私有化/B2B/数据流通', 'P2', '113人天', '-'],
        ]}
        defaultTextStyle={{ fontSize: 12, color: '#1E3A5F' }}
        defaultCellStyle={{ border: { left: { width: 1, color: '#E2E8F0' }, right: { width: 1, color: '#E2E8F0' }, top: { width: 1, color: '#E2E8F0' }, bottom: { width: 1, color: '#E2E8F0' } } }}
      />
    </Box>
    <Box style={{ display: 'flex', flexDirection: 'column', width: '35%', gap: '16px', justifyContent: 'center' }}>
      <Box style={{ padding: '20px', background: '#1E3A5F', borderRadius: '12px' }}>
        <Text style={{ fontSize: '14px', color: '#06B6D4', fontWeight: '600' }}>P0 · Must-have</Text>
        <Text style={{ fontSize: '40px', color: '#FFFFFF', fontWeight: 'bold', marginTop: '8px' }}>11条</Text>
        <Text style={{ fontSize: '13px', color: 'rgba(255,255,255,0.7)' }}>132人天 · v1.0必须交付</Text>
        <Text style={{ fontSize: '12px', color: '#06B6D4', marginTop: '8px' }}>科研覆盖 6/11项</Text>
      </Box>
      <Box style={{ padding: '20px', background: '#3B82F6', borderRadius: '12px' }}>
        <Text style={{ fontSize: '14px', color: '#FFFFFF', fontWeight: '600' }}>P1 · Should-have</Text>
        <Text style={{ fontSize: '40px', color: '#FFFFFF', fontWeight: 'bold', marginTop: '8px' }}>14条</Text>
        <Text style={{ fontSize: '13px', color: 'rgba(255,255,255,0.8)' }}>163人天 · v1.0交付</Text>
        <Text style={{ fontSize: '12px', color: '#FFFFFF', marginTop: '8px' }}>科研覆盖 5/11项</Text>
      </Box>
      <Box style={{ padding: '20px', background: '#06B6D4', borderRadius: '12px' }}>
        <Text style={{ fontSize: '14px', color: '#FFFFFF', fontWeight: '600' }}>P2 · Nice-to-have</Text>
        <Text style={{ fontSize: '40px', color: '#FFFFFF', fontWeight: 'bold', marginTop: '8px' }}>9条</Text>
        <Text style={{ fontSize: '13px', color: 'rgba(255,255,255,0.8)' }}>113人天 · v2.0+交付</Text>
      </Box>
    </Box>
  </Box>
  <Box style={{ display: 'flex', justifyContent: 'center', marginTop: '12px' }}>
    <Text style={{ fontSize: '13px', color: '#1E3A5F', fontWeight: '600' }}>科研11项工作流 · 100%覆盖（v1.0确保7/11，Phase 3可扩展至11/11）</Text>
  </Box>
</Slide>
