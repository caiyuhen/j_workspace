<Slide width={1280} height={720} style={{ display: 'flex', flexDirection: 'column', padding: '40px 64px', background: '#FFFFFF' }}>
  <Box style={{ display: 'flex', flexDirection: 'row', alignItems: 'center', gap: '12px' }}>
    <Box style={{ width: '4px', height: '32px', background: '#06B6D4', borderRadius: '2px' }} />
    <Text style={{ fontSize: '32px', color: '#1E3A5F', fontWeight: 'bold' }}>行业痛点全景</Text>
    <Box style={{ marginLeft: '16px', padding: '4px 12px', background: '#3B82F6', borderRadius: '12px' }}>
      <Text style={{ fontSize: '14px', color: '#FFFFFF', fontWeight: '600' }}>32项痛点</Text>
    </Box>
  </Box>
  <Box style={{ width: '100%', height: '2px', background: 'linear-gradient(90deg, #3B82F6, #06B6D4)', marginTop: '8px' }} />
  <Box style={{ display: 'flex', flexDirection: 'row', gap: '24px', marginTop: '24px', flex: 1 }}>
    <Box style={{ display: 'flex', flexDirection: 'column', width: '60%' }}>
      <Table
        style={{ width: 720, height: 460 }}
        cells={[
          ['维度', '核心痛点', '现状', '目标'],
          ['医生·医', '病历撰写效率低（5-8分钟/份）', '70%甲级率', '≤2-3分钟 · 88%+'],
          ['', '用药风险检查不足（精准率40%-60%）', '误报率高', '≥90%精准 · 降70%错误'],
          ['', '急诊分诊准确率低（约80%）', '15-30分钟通知', '≥95% · <1分钟'],
          ['医生·研', '标书撰写1-3个月', '文献检索困难', '1-2周 · 去重95%+'],
          ['', '单篇论文阅读45-60分钟', '数据提取遗漏15-20%', '10-15分钟 · <5%遗漏'],
          ['', 'CSR撰写2-4个月', '工具碎片化', '2-3周 · 全流程串联'],
          ['医院', '病历合规审查覆盖率约10%', '人工抽查', '100%覆盖 · 降60%人力'],
          ['', '手术室利用率60%-70%', '排班效率低', '≥85%利用率'],
          ['患者', '候诊2-4小时 · 慢病管理断档', '依从性约50%', '降30%候诊 · ≥80%依从'],
        ]}
        defaultTextStyle={{ fontSize: 13, color: '#1E3A5F' }}
        defaultCellStyle={{ border: { left: { width: 1, color: '#E2E8F0' }, right: { width: 1, color: '#E2E8F0' }, top: { width: 1, color: '#E2E8F0' }, bottom: { width: 1, color: '#E2E8F0' } } }}
      />
    </Box>
    <Box style={{ display: 'flex', flexDirection: 'column', width: '40%', gap: '16px', justifyContent: 'center' }}>
      <Box style={{ padding: '20px', background: '#1E3A5F', borderRadius: '12px' }}>
        <Text style={{ fontSize: '14px', color: '#06B6D4', fontWeight: '600' }}>医生维度</Text>
        <Text style={{ fontSize: '13px', color: '#FFFFFF', marginTop: '8px', lineHeight: '1.5' }}>医（5项）· 教（3项）<br/>研（11项）· 管（3项）</Text>
        <Text style={{ fontSize: '28px', color: '#06B6D4', fontWeight: 'bold', marginTop: '8px' }}>22项</Text>
      </Box>
      <Box style={{ padding: '20px', background: '#3B82F6', borderRadius: '12px' }}>
        <Text style={{ fontSize: '14px', color: '#FFFFFF', fontWeight: '600' }}>医院维度</Text>
        <Text style={{ fontSize: '13px', color: 'rgba(255,255,255,0.8)', marginTop: '8px', lineHeight: '1.5' }}>开源 · 节流<br/>风控 · 合规</Text>
        <Text style={{ fontSize: '28px', color: '#FFFFFF', fontWeight: 'bold', marginTop: '8px' }}>5项</Text>
      </Box>
      <Box style={{ padding: '20px', background: '#06B6D4', borderRadius: '12px' }}>
        <Text style={{ fontSize: '14px', color: '#FFFFFF', fontWeight: '600' }}>患者维度</Text>
        <Text style={{ fontSize: '13px', color: 'rgba(255,255,255,0.8)', marginTop: '8px', lineHeight: '1.5' }}>诊前 · 诊中<br/>诊后 · 日常管理</Text>
        <Text style={{ fontSize: '28px', color: '#FFFFFF', fontWeight: 'bold', marginTop: '8px' }}>5项</Text>
      </Box>
    </Box>
  </Box>
</Slide>
