<Slide width={1280} height={720} style={{ display: 'flex', flexDirection: 'column', padding: '40px 64px', background: '#FFFFFF' }}>
  <Box style={{ display: 'flex', flexDirection: 'row', alignItems: 'center', gap: '12px' }}>
    <Box style={{ width: '4px', height: '32px', background: '#06B6D4', borderRadius: '2px' }} />
    <Text style={{ fontSize: '32px', color: '#1E3A5F', fontWeight: 'bold' }}>SWOT 分析</Text>
  </Box>
  <Box style={{ width: '100%', height: '2px', background: 'linear-gradient(90deg, #3B82F6, #06B6D4)', marginTop: '8px' }} />
  
  <Box style={{ display: 'flex', flexDirection: 'row', gap: '16px', marginTop: '24px', flex: 1 }}>
    {/* S - 优势 */}
    <Box style={{ display: 'flex', flexDirection: 'column', flex: 1, padding: '16px 20px', background: '#E0F2FE', borderRadius: '12px' }}>
      <Box style={{ display: 'flex', flexDirection: 'row', alignItems: 'center', gap: '8px', marginBottom: '12px' }}>
        <Text style={{ fontSize: '20px', color: '#0369A1', fontWeight: 'bold' }}>S</Text>
        <Text style={{ fontSize: '14px', color: '#0369A1', fontWeight: '600' }}>优势</Text>
      </Box>
      <Text style={{ fontSize: '11px', color: '#1E3A5F', lineHeight: '1.5' }}>• 8 大功能模块全覆盖，诊疗全流程闭环</Text>
      <Text style={{ fontSize: '11px', color: '#1E3A5F', lineHeight: '1.5' }}>• 医疗级 NLP 模型，病历生成效率提升 30-50%</Text>
      <Text style={{ fontSize: '11px', color: '#1E3A5F', lineHeight: '1.5' }}>• 院内知识管理、医患沟通助手差异化能力</Text>
      <Text style={{ fontSize: '11px', color: '#1E3A5F', lineHeight: '1.5' }}>• 订阅制 + 按效果付费，商业模式创新</Text>
    </Box>
    
    {/* W - 劣势 */}
    <Box style={{ display: 'flex', flexDirection: 'column', flex: 1, padding: '16px 20px', background: '#FEF3C7', borderRadius: '12px' }}>
      <Box style={{ display: 'flex', flexDirection: 'row', alignItems: 'center', gap: '8px', marginBottom: '12px' }}>
        <Text style={{ fontSize: '20px', color: '#B45309', fontWeight: 'bold' }}>W</Text>
        <Text style={{ fontSize: '14px', color: '#B45309', fontWeight: '600' }}>劣势</Text>
      </Box>
      <Text style={{ fontSize: '11px', color: '#1E3A5F', lineHeight: '1.5' }}>• 相比互联网巨头资金差距大</Text>
      <Text style={{ fontSize: '11px', color: '#1E3A5F', lineHeight: '1.5' }}>• 三类医疗器械认证周期 12-18 个月</Text>
      <Text style={{ fontSize: '11px', color: '#1E3A5F', lineHeight: '1.5' }}>• 无硬件捆绑，单独采购说服成本高</Text>
      <Text style={{ fontSize: '11px', color: '#1E3A5F', lineHeight: '1.5' }}>• 复合型人才稀缺，年薪超 150 万</Text>
    </Box>
    
    {/* O - 机会 */}
    <Box style={{ display: 'flex', flexDirection: 'column', flex: 1, padding: '16px 20px', background: '#D1FAE5', borderRadius: '12px' }}>
      <Box style={{ display: 'flex', flexDirection: 'row', alignItems: 'center', gap: '8px', marginBottom: '12px' }}>
        <Text style={{ fontSize: '20px', color: '#065F46', fontWeight: 'bold' }}>O</Text>
        <Text style={{ fontSize: '14px', color: '#065F46', fontWeight: '600' }}>机会</Text>
      </Box>
      <Text style={{ fontSize: '11px', color: '#1E3A5F', lineHeight: '1.5' }}>• 2025 年中国市场预计突破 2200 亿元</Text>
      <Text style={{ fontSize: '11px', color: '#1E3A5F', lineHeight: '1.5' }}>• "人工智能 + 医疗卫生"国家战略支持</Text>
      <Text style={{ fontSize: '11px', color: '#1E3A5F', lineHeight: '1.5' }}>• 基层市场渗透率仅 40%，"千县工程"</Text>
      <Text style={{ fontSize: '11px', color: '#1E3A5F', lineHeight: '1.5' }}>• AI+ 保险 C 端付费模式��索</Text>
    </Box>
    
    {/* T - 威胁 */}
    <Box style={{ display: 'flex', flexDirection: 'column', flex: 1, padding: '16px 20px', background: '#FEE2E2', borderRadius: '12px' }}>
      <Box style={{ display: 'flex', flexDirection: 'row', alignItems: 'center', gap: '8px', marginBottom: '12px' }}>
        <Text style={{ fontSize: '20px', color: '#991B1B', fontWeight: 'bold' }}>T</Text>
        <Text style={{ fontSize: '14px', color: '#991B1B', fontWeight: '600' }}>威胁</Text>
      </Box>
      <Text style={{ fontSize: '11px', color: '#1E3A5F', lineHeight: '1.5' }}>• 腾讯觅影、百度灵医等巨头加速入场</Text>
      <Text style={{ fontSize: '11px', color: '#1E3A5F', lineHeight: '1.5' }}>• 联影智能"设备+AI"捆绑快速占市场</Text>
      <Text style={{ fontSize: '11px', color: '#1E3A5F', lineHeight: '1.5' }}>• 数据安全法规趋严，合规成本上升</Text>
      <Text style={{ fontSize: '11px', color: '#1E3A5F', lineHeight: '1.5' }}>• 算法责任界定不清，医疗纠纷风险</Text>
    </Box>
  </Box>
  
  <Box style={{ display: 'flex', justifyContent: 'space-between', marginTop: '16px', padding: '12px 16px', background: '#F1F5F9', borderRadius: '8px' }}>
    <Text style={{ fontSize: '12px', color: '#64748B', fontWeight: '600' }}>战略建议：</Text>
    <Text style={{ fontSize: '11px', color: '#475569', lineHeight: '1.4' }}>
      <Tspan fontWeight="600">S+O：</Tspan>深耕全流程定位，快速下沉县域医院｜
      <Tspan fontWeight="600">W+O：</Tspan>加速三类证申报，建立医院生态｜
      <Tspan fontWeight="600">S+T/W+T：</Tspan>构建专利护城河，深化专科壁垒
    </Text>
  </Box>
</Slide>
