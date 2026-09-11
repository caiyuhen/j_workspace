<Slide width={1280} height={720} style={{ display: 'flex', flexDirection: 'column', padding: '40px 64px', background: '#FFFFFF' }}>
  <Box style={{ display: 'flex', flexDirection: 'row', alignItems: 'center', gap: '12px' }}>
    <Box style={{ width: '4px', height: '32px', background: '#06B6D4', borderRadius: '2px' }} />
    <Text style={{ fontSize: '32px', color: '#1E3A5F', fontWeight: 'bold' }}>开发路线图</Text>
    <Box style={{ marginLeft: '16px', padding: '4px 12px', background: '#3B82F6', borderRadius: '12px' }}>
      <Text style={{ fontSize: '14px', color: '#FFFFFF', fontWeight: '600' }}>10周 · 3阶段 · 9人团队</Text>
    </Box>
  </Box>
  <Box style={{ width: '100%', height: '2px', background: 'linear-gradient(90deg, #3B82F6, #06B6D4)', marginTop: '8px' }} />
  <Box style={{ display: 'flex', flexDirection: 'column', marginTop: '24px', gap: '12px' }}>
    <Box style={{ display: 'flex', flexDirection: 'row', gap: '4px' }}>
      <Box style={{ width: '80px' }} />
      <Box style={{ flex: 1, display: 'flex', flexDirection: 'row' }}>
        {[1,2,3,4,5,6,7,8,9,10].map((w, i) => (
          <Box key={i} style={{ flex: 1, textAlign: 'center' }}>
            <Text style={{ fontSize: '11px', color: '#64748B' }}>W{w}</Text>
          </Box>
        ))}
      </Box>
    </Box>
    <Box style={{ display: 'flex', flexDirection: 'row', gap: '4px', alignItems: 'center' }}>
      <Box style={{ width: '80px' }}>
        <Text style={{ fontSize: '12px', color: '#1E3A5F', fontWeight: 'bold' }}>Phase 1</Text>
      </Box>
      <Box style={{ flex: 4, height: '36px', background: '#1E3A5F', borderRadius: '6px', display: 'flex', alignItems: 'center', paddingLeft: '12px' }}>
        <Text style={{ fontSize: '12px', color: '#FFFFFF', fontWeight: '600' }}>基础架构与核心能力</Text>
      </Box>
      <Box style={{ flex: 6 }} />
    </Box>
    <Box style={{ display: 'flex', flexDirection: 'row', gap: '4px', alignItems: 'center' }}>
      <Box style={{ width: '80px' }}>
        <Text style={{ fontSize: '12px', color: '#1E3A5F', fontWeight: 'bold' }}>Phase 2</Text>
      </Box>
      <Box style={{ flex: 2 }} />
      <Box style={{ flex: 4, height: '36px', background: '#3B82F6', borderRadius: '6px', display: 'flex', alignItems: 'center', paddingLeft: '12px' }}>
        <Text style={{ fontSize: '12px', color: '#FFFFFF', fontWeight: '600' }}>垂直功能与科研工作流</Text>
      </Box>
      <Box style={{ flex: 4 }} />
    </Box>
    <Box style={{ display: 'flex', flexDirection: 'row', gap: '4px', alignItems: 'center' }}>
      <Box style={{ width: '80px' }}>
        <Text style={{ fontSize: '12px', color: '#1E3A5F', fontWeight: 'bold' }}>Phase 3</Text>
      </Box>
      <Box style={{ flex: 6 }} />
      <Box style={{ flex: 2, height: '36px', background: '#06B6D4', borderRadius: '6px', display: 'flex', alignItems: 'center', paddingLeft: '12px' }}>
        <Text style={{ fontSize: '12px', color: '#FFFFFF', fontWeight: '600' }}>集成测试上线</Text>
      </Box>
      <Box style={{ flex: 2 }} />
    </Box>
  </Box>
  <Box style={{ display: 'flex', flexDirection: 'row', gap: '12px', marginTop: '20px' }}>
    <Box style={{ flex: 1, padding: '14px', background: '#F1F5F9', borderRadius: '10px', borderLeft: '4px solid #1E3A5F' }}>
      <Text style={{ fontSize: '13px', color: '#1E3A5F', fontWeight: 'bold' }}>M1 · W2末</Text>
      <Text style={{ fontSize: '11px', color: '#64748B', marginTop: '4px' }}>架构底座+模型路由上线</Text>
    </Box>
    <Box style={{ flex: 1, padding: '14px', background: '#F1F5F9', borderRadius: '10px', borderLeft: '4px solid #1E3A5F' }}>
      <Text style={{ fontSize: '13px', color: '#1E3A5F', fontWeight: 'bold' }}>M2 · W3末</Text>
      <Text style={{ fontSize: '11px', color: '#64748B', marginTop: '4px' }}>EMR引擎+质控可用</Text>
    </Box>
    <Box style={{ flex: 1, padding: '14px', background: '#F1F5F9', borderRadius: '10px', borderLeft: '4px solid #1E3A5F' }}>
      <Text style={{ fontSize: '13px', color: '#1E3A5F', fontWeight: 'bold' }}>M3 · W4末</Text>
      <Text style={{ fontSize: '11px', color: '#64748B', marginTop: '4px' }}>P0 API+计费上线</Text>
    </Box>
    <Box style={{ flex: 1, padding: '14px', background: '#F1F5F9', borderRadius: '10px', borderLeft: '4px solid #3B82F6' }}>
      <Text style={{ fontSize: '13px', color: '#1E3A5F', fontWeight: 'bold' }}>M4 · W6末</Text>
      <Text style={{ fontSize: '11px', color: '#64748B', marginTop: '4px' }}>科研工具链6项可用</Text>
    </Box>
  </Box>
  <Box style={{ display: 'flex', flexDirection: 'row', gap: '12px', marginTop: '8px' }}>
    <Box style={{ flex: 1, padding: '14px', background: '#F1F5F9', borderRadius: '10px', borderLeft: '4px solid #3B82F6' }}>
      <Text style={{ fontSize: '13px', color: '#1E3A5F', fontWeight: 'bold' }}>M5 · W7末</Text>
      <Text style={{ fontSize: '11px', color: '#64748B', marginTop: '4px' }}>患者功能+SaaS控制台</Text>
    </Box>
    <Box style={{ flex: 1, padding: '14px', background: '#F1F5F9', borderRadius: '10px', borderLeft: '4px solid #3B82F6' }}>
      <Text style={{ fontSize: '13px', color: '#1E3A5F', fontWeight: 'bold' }}>M6 · W8末</Text>
      <Text style={{ fontSize: '11px', color: '#64748B', marginTop: '4px' }}>管理功能+合规审查</Text>
    </Box>
    <Box style={{ flex: 1, padding: '14px', background: '#F1F5F9', borderRadius: '10px', borderLeft: '4px solid #06B6D4' }}>
      <Text style={{ fontSize: '13px', color: '#1E3A5F', fontWeight: 'bold' }}>M7 · W9末</Text>
      <Text style={{ fontSize: '11px', color: '#64748B', marginTop: '4px' }}>集成适配器+私有化</Text>
    </Box>
    <Box style={{ flex: 1, padding: '14px', background: '#F1F5F9', borderRadius: '10px', borderLeft: '4px solid #06B6D4' }}>
      <Text style={{ fontSize: '13px', color: '#1E3A5F', fontWeight: 'bold' }}>M8 · W10末</Text>
      <Text style={{ fontSize: '11px', color: '#64748B', marginTop: '4px' }}>v1.0正式发布</Text>
    </Box>
  </Box>
  <Box style={{ display: 'flex', justifyContent: 'center', marginTop: '16px' }}>
    <Text style={{ fontSize: '13px', color: '#1E3A5F', fontWeight: '600' }}>痛点覆盖率：v1.0达75%-87.5%（24-28/32项），科研11项100%覆盖</Text>
  </Box>
</Slide>
