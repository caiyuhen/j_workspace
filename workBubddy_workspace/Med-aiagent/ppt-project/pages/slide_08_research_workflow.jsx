<Slide width={1280} height={720} style={{ display: 'flex', flexDirection: 'column', padding: '40px 64px', background: '#FFFFFF' }}>
  <Box style={{ display: 'flex', flexDirection: 'row', alignItems: 'center', gap: '12px' }}>
    <Box style={{ width: '4px', height: '32px', background: '#06B6D4', borderRadius: '2px' }} />
    <Text style={{ fontSize: '32px', color: '#1E3A5F', fontWeight: 'bold' }}>科研工作流 Agent 串联</Text>
    <Box style={{ marginLeft: '16px', padding: '4px 12px', background: '#06B6D4', borderRadius: '12px' }}>
      <Text style={{ fontSize: '14px', color: '#FFFFFF', fontWeight: '600' }}>11项 · 8/8覆盖</Text>
    </Box>
  </Box>
  <Box style={{ width: '100%', height: '2px', background: 'linear-gradient(90deg, #3B82F6, #06B6D4)', marginTop: '8px' }} />
  <Box style={{ display: 'flex', flexDirection: 'column', marginTop: '20px', gap: '8px' }}>
    <Box style={{ display: 'flex', flexDirection: 'row', gap: '6px', alignItems: 'center' }}>
      <Box style={{ padding: '8px 12px', background: '#1E3A5F', borderRadius: '6px', minWidth: '100px' }}>
        <Text style={{ fontSize: '11px', color: '#06B6D4', fontWeight: 'bold' }}>1 课题申请</Text>
      </Box>
      <FAIcon name="arrow-right" fill="#3B82F6" width={12} height={12} />
      <Box style={{ padding: '8px 12px', background: '#3B82F6', borderRadius: '6px', minWidth: '100px' }}>
        <Text style={{ fontSize: '11px', color: '#FFFFFF', fontWeight: 'bold' }}>2 研究设计</Text>
      </Box>
      <FAIcon name="arrow-right" fill="#3B82F6" width={12} height={12} />
      <Box style={{ padding: '8px 12px', background: '#3B82F6', borderRadius: '6px', minWidth: '100px' }}>
        <Text style={{ fontSize: '11px', color: '#FFFFFF', fontWeight: 'bold' }}>3 文献检索</Text>
      </Box>
      <FAIcon name="arrow-right" fill="#3B82F6" width={12} height={12} />
      <Box style={{ padding: '8px 12px', background: '#3B82F6', borderRadius: '6px', minWidth: '100px' }}>
        <Text style={{ fontSize: '11px', color: '#FFFFFF', fontWeight: 'bold' }}>4 论文阅读</Text>
      </Box>
      <FAIcon name="arrow-right" fill="#3B82F6" width={12} height={12} />
      <Box style={{ padding: '8px 12px', background: '#3B82F6', borderRadius: '6px', minWidth: '100px' }}>
        <Text style={{ fontSize: '11px', color: '#FFFFFF', fontWeight: 'bold' }}>5 多文对比</Text>
      </Box>
      <FAIcon name="arrow-right" fill="#3B82F6" width={12} height={12} />
      <Box style={{ padding: '8px 12px', background: '#06B6D4', borderRadius: '6px', minWidth: '100px' }}>
        <Text style={{ fontSize: '11px', color: '#FFFFFF', fontWeight: 'bold' }}>6 方案编写</Text>
      </Box>
    </Box>
    <Box style={{ display: 'flex', flexDirection: 'row', gap: '6px', alignItems: 'center', marginLeft: '40px' }}>
      <FAIcon name="arrow-down" fill="#64748B" width={14} height={14} />
      <Text style={{ fontSize: '12px', color: '#64748B' }}>方案定稿 → 并行触发</Text>
    </Box>
    <Box style={{ display: 'flex', flexDirection: 'row', gap: '6px', alignItems: 'center', marginLeft: '80px' }}>
      <Box style={{ padding: '8px 12px', background: '#06B6D4', borderRadius: '6px', minWidth: '100px' }}>
        <Text style={{ fontSize: '11px', color: '#FFFFFF', fontWeight: 'bold' }}>7 样本量计算</Text>
      </Box>
      <FAIcon name="arrow-right" fill="#06B6D4" width={12} height={12} />
      <Box style={{ padding: '8px 12px', background: '#06B6D4', borderRadius: '6px', minWidth: '100px' }}>
        <Text style={{ fontSize: '11px', color: '#FFFFFF', fontWeight: 'bold' }}>8 eCRF设计</Text>
      </Box>
      <FAIcon name="arrow-right" fill="#06B6D4" width={12} height={12} />
      <Box style={{ padding: '8px 12px', background: '#06B6D4', borderRadius: '6px', minWidth: '100px' }}>
        <Text style={{ fontSize: '11px', color: '#FFFFFF', fontWeight: 'bold' }}>9 数据管理</Text>
      </Box>
      <FAIcon name="arrow-right" fill="#06B6D4" width={12} height={12} />
      <Box style={{ padding: '8px 12px', background: '#06B6D4', borderRadius: '6px', minWidth: '100px' }}>
        <Text style={{ fontSize: '11px', color: '#FFFFFF', fontWeight: 'bold' }}>10 SAP编写</Text>
      </Box>
      <FAIcon name="arrow-right" fill="#06B6D4" width={12} height={12} />
      <Box style={{ padding: '8px 12px', background: '#1E3A5F', borderRadius: '6px', minWidth: '100px' }}>
        <Text style={{ fontSize: '11px', color: '#06B6D4', fontWeight: 'bold' }}>11 CSR编写</Text>
      </Box>
    </Box>
  </Box>
  <Box style={{ display: 'flex', flexDirection: 'row', gap: '16px', marginTop: '24px' }}>
    <Box style={{ flex: 1, padding: '16px', background: '#F1F5F9', borderRadius: '12px', borderLeft: '4px solid #3B82F6' }}>
      <FAIcon name="link" fill="#3B82F6" width={20} height={20} />
      <Text style={{ fontSize: '14px', color: '#1E3A5F', fontWeight: 'bold', marginTop: '6px' }}>事件驱动串联</Text>
      <Text style={{ fontSize: '12px', color: '#64748B', marginTop: '4px', lineHeight: '1.5' }}>各环节通过Hook事件总线自动触发下一环节，非人工切换工具</Text>
    </Box>
    <Box style={{ flex: 1, padding: '16px', background: '#F1F5F9', borderRadius: '12px', borderLeft: '4px solid #06B6D4' }}>
      <FAIcon name="database" fill="#06B6D4" width={20} height={20} />
      <Text style={{ fontSize: '14px', color: '#1E3A5F', fontWeight: 'bold', marginTop: '6px' }}>共享记忆上下文</Text>
      <Text style={{ fontSize: '12px', color: '#64748B', marginTop: '4px', lineHeight: '1.5' }}>所有环节Agent共享研究上下文，避免信息丢失和重复输入</Text>
    </Box>
    <Box style={{ flex: 1, padding: '16px', background: '#F1F5F9', borderRadius: '12px', borderLeft: '4px solid #3B82F6' }}>
      <FAIcon name="sync" fill="#3B82F6" width={20} height={20} />
      <Text style={{ fontSize: '14px', color: '#1E3A5F', fontWeight: 'bold', marginTop: '6px' }}>自进化技能复用</Text>
      <Text style={{ fontSize: '12px', color: '#64748B', marginTop: '4px', lineHeight: '1.5' }}>成功方案模板、统计策略自动沉淀为可复用技能</Text>
    </Box>
    <Box style={{ flex: 1, padding: '16px', background: '#F1F5F9', borderRadius: '12px', borderLeft: '4px solid #06B6D4' }}>
      <FAIcon name="clock" fill="#06B6D4" width={20} height={20} />
      <Text style={{ fontSize: '14px', color: '#1E3A5F', fontWeight: 'bold', marginTop: '6px' }}>持续运行</Text>
      <Text style={{ fontSize: '12px', color: '#64748B', marginTop: '4px', lineHeight: '1.5' }}>文献检索和数据质控Agent通过Cron持续运行</Text>
    </Box>
  </Box>
  <Box style={{ display: 'flex', justifyContent: 'center', marginTop: '16px' }}>
    <Text style={{ fontSize: '13px', color: '#1E3A5F', fontWeight: '600' }}>竞品最高覆盖 3.5/8（梅斯医学）· 我们 8/8（100%）—— 最大差异化空白</Text>
  </Box>
</Slide>
