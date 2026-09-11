<Slide width={1280} height={720} style={{ display: 'flex', flexDirection: 'column', padding: '40px 64px', background: '#FFFFFF' }}>
  <Box style={{ display: 'flex', flexDirection: 'row', alignItems: 'center', gap: '12px' }}>
    <Box style={{ width: '4px', height: '32px', background: '#06B6D4', borderRadius: '2px' }} />
    <Text style={{ fontSize: '32px', color: '#1E3A5F', fontWeight: 'bold' }}>系统技术架构</Text>
    <Box style={{ marginLeft: '16px', padding: '4px 12px', background: '#3B82F6', borderRadius: '12px' }}>
      <Text style={{ fontSize: '14px', color: '#FFFFFF', fontWeight: '600' }}>六层架构 · 模型无关</Text>
    </Box>
  </Box>
  <Box style={{ width: '100%', height: '2px', background: 'linear-gradient(90deg, #3B82F6, #06B6D4)', marginTop: '8px' }} />
  <Box style={{ display: 'flex', flexDirection: 'row', gap: '16px', marginTop: '16px', flex: 1 }}>
    <Box style={{ display: 'flex', flexDirection: 'column', width: '58%', gap: '4px' }}>
      <Box style={{ padding: '6px 14px', background: '#1E3A5F', borderRadius: '6px', display: 'flex', flexDirection: 'row', alignItems: 'center', gap: '8px' }}>
        <FAIcon name="shield-alt" fill="#06B6D4" width={14} height={14} />
        <Text style={{ fontSize: '12px', color: '#06B6D4', fontWeight: 'bold' }}>横切层 · 安全合规</Text>
        <Text style={{ fontSize: '11px', color: '#FFFFFF' }}>数据脱敏 · 审计日志 · 权限控制 · 等保2.0/HIPAA/GxP</Text>
      </Box>
      <Box style={{ padding: '8px 14px', background: '#3B82F6', borderRadius: '8px' }}>
        <Box style={{ display: 'flex', flexDirection: 'row', alignItems: 'center', gap: '8px' }}>
          <Text style={{ fontSize: '13px', color: '#FFFFFF', fontWeight: 'bold' }}>L1 接入层</Text>
          <Text style={{ fontSize: '11px', color: 'rgba(255,255,255,0.7)' }}>20+渠道触达</Text>
        </Box>
        <Text style={{ fontSize: '11px', color: 'rgba(255,255,255,0.8)', marginTop: '2px' }}>HIS/EMR嵌入 · APP/小程序 · 微信/企微 · BI仪表盘 · API网关 · 钉钉 · 可穿戴设备</Text>
      </Box>
      <Box style={{ padding: '8px 14px', background: '#1E3A5F', borderRadius: '8px' }}>
        <Box style={{ display: 'flex', flexDirection: 'row', alignItems: 'center', gap: '8px' }}>
          <Text style={{ fontSize: '13px', color: '#06B6D4', fontWeight: 'bold' }}>L2 编排层（核心）</Text>
          <Text style={{ fontSize: '11px', color: 'rgba(255,255,255,0.6)' }}>Hook + Loop 双引擎</Text>
        </Box>
        <Box style={{ display: 'flex', flexDirection: 'row', gap: '8px', marginTop: '4px' }}>
          <Box style={{ flex: 1, padding: '4px 8px', background: 'rgba(59,130,246,0.3)', borderRadius: '4px' }}>
            <Text style={{ fontSize: '10px', color: '#3B82F6', fontWeight: 'bold' }}>Hook引擎</Text>
            <Text style={{ fontSize: '10px', color: 'rgba(255,255,255,0.6)' }}>事件总线 · 触发规则 · Cron</Text>
          </Box>
          <Box style={{ flex: 1, padding: '4px 8px', background: 'rgba(6,182,212,0.3)', borderRadius: '4px' }}>
            <Text style={{ fontSize: '10px', color: '#06B6D4', fontWeight: 'bold' }}>Loop引擎</Text>
            <Text style={{ fontSize: '10px', color: 'rgba(255,255,255,0.6)' }}>感知→推理→决策→执行→反馈</Text>
          </Box>
          <Box style={{ flex: 1, padding: '4px 8px', background: 'rgba(255,255,255,0.1)', borderRadius: '4px' }}>
            <Text style={{ fontSize: '10px', color: '#FFFFFF', fontWeight: 'bold' }}>200+模型路由</Text>
            <Text style={{ fontSize: '10px', color: 'rgba(255,255,255,0.6)' }}>7B→70B+ 按任务选模型</Text>
          </Box>
        </Box>
        <Text style={{ fontSize: '10px', color: 'rgba(255,255,255,0.5)', marginTop: '4px' }}>三层技能体系：基础层(通用医疗) + 专科层(科室知识包) + 机构层(定制工作流)</Text>
      </Box>
      <Box style={{ padding: '8px 14px', background: '#F1F5F9', borderRadius: '8px' }}>
        <Box style={{ display: 'flex', flexDirection: 'row', alignItems: 'center', gap: '8px' }}>
          <Text style={{ fontSize: '13px', color: '#1E3A5F', fontWeight: 'bold' }}>L3 执行层</Text>
        </Box>
        <Text style={{ fontSize: '11px', color: '#64748B', marginTop: '2px' }}>沙盒执行(Docker/SSH/Daytona/Modal) · 子Agent并行调度(RPC) · 代码执行(Python/R/SAS)</Text>
      </Box>
      <Box style={{ display: 'flex', flexDirection: 'row', gap: '4px' }}>
        <Box style={{ flex: 1, padding: '8px 14px', background: '#F1F5F9', borderRadius: '8px' }}>
          <Text style={{ fontSize: '13px', color: '#1E3A5F', fontWeight: 'bold' }}>L4 工具层</Text>
          <Text style={{ fontSize: '10px', color: '#64748B', marginTop: '2px' }}>临床工具(HIS/LIS/PACS/药品)</Text>
          <Text style={{ fontSize: '10px', color: '#64748B' }}>科研工具(PubMed/CNKI/SAS)</Text>
          <Text style={{ fontSize: '10px', color: '#3B82F6', marginTop: '2px' }}>MCP协议标准化</Text>
        </Box>
        <Box style={{ flex: 1, padding: '8px 14px', background: '#F1F5F9', borderRadius: '8px' }}>
          <Text style={{ fontSize: '13px', color: '#1E3A5F', fontWeight: 'bold' }}>L5 数据层</Text>
          <Text style={{ fontSize: '10px', color: '#64748B', marginTop: '2px' }}>知识图谱(ICD-10/SNOMED/RxNorm)</Text>
          <Text style={{ fontSize: '10px', color: '#64748B' }}>CDISC/MedDRA · 文献证据库</Text>
          <Text style={{ fontSize: '10px', color: '#06B6D4', marginTop: '2px' }}>四层记忆(短期+长期+图谱+策略)</Text>
        </Box>
      </Box>
      <Box style={{ padding: '8px 14px', background: '#F1F5F9', borderRadius: '8px' }}>
        <Box style={{ display: 'flex', flexDirection: 'row', alignItems: 'center', gap: '8px' }}>
          <Text style={{ fontSize: '13px', color: '#1E3A5F', fontWeight: 'bold' }}>L6 基础设施层</Text>
        </Box>
        <Text style={{ fontSize: '11px', color: '#64748B', marginTop: '2px' }}>Docker/K8s · GPU推理集群(vLLM/TensorRT) · Kafka/RabbitMQ · Milvus(向量DB) · PostgreSQL · Redis · ELK</Text>
      </Box>
    </Box>
    <Box style={{ display: 'flex', flexDirection: 'column', width: '42%', gap: '10px', justifyContent: 'center' }}>
      <Box style={{ padding: '16px', background: '#1E3A5F', borderRadius: '12px' }}>
        <Text style={{ fontSize: '14px', color: '#06B6D4', fontWeight: 'bold' }}>模型无关架构</Text>
        <Text style={{ fontSize: '12px', color: '#FFFFFF', marginTop: '8px', lineHeight: '1.5' }}>200+大模型智能路由，按任务复杂度自动选模型</Text>
        <Box style={{ display: 'flex', flexDirection: 'column', gap: '4px', marginTop: '8px' }}>
          <Box style={{ display: 'flex', flexDirection: 'row', alignItems: 'center', gap: '8px' }}>
            <Box style={{ width: '8px', height: '8px', background: '#06B6D4', borderRadius: '4px' }} />
            <Text style={{ fontSize: '11px', color: 'rgba(255,255,255,0.8)' }}>简单质控 → 7B小模型 (低成本/低延迟)</Text>
          </Box>
          <Box style={{ display: 'flex', flexDirection: 'row', alignItems: 'center', gap: '8px' }}>
            <Box style={{ width: '8px', height: '8px', background: '#3B82F6', borderRadius: '4px' }} />
            <Text style={{ fontSize: '11px', color: 'rgba(255,255,255,0.8)' }}>病历生成 → 30-70B中模型 (质量成本平衡)</Text>
          </Box>
          <Box style={{ display: 'flex', flexDirection: 'row', alignItems: 'center', gap: '8px' }}>
            <Box style={{ width: '8px', height: '8px', background: '#06B6D4', borderRadius: '4px' }} />
            <Text style={{ fontSize: '11px', color: 'rgba(255,255,255,0.8)' }}>复杂诊断 → 70B+大模型 (高质量推理)</Text>
          </Box>
          <Box style={{ display: 'flex', flexDirection: 'row', alignItems: 'center', gap: '8px' }}>
            <Box style={{ width: '8px', height: '8px', background: '#3B82F6', borderRadius: '4px' }} />
            <Text style={{ fontSize: '11px', color: 'rgba(255,255,255,0.8)' }}>科研方案 → 推理增强模型 (多步规划)</Text>
          </Box>
        </Box>
      </Box>
      <Box style={{ padding: '16px', background: '#3B82F6', borderRadius: '12px' }}>
        <Text style={{ fontSize: '14px', color: '#FFFFFF', fontWeight: 'bold' }}>能力复用</Text>
        <Box style={{ display: 'flex', flexDirection: 'column', gap: '4px', marginTop: '8px' }}>
          <Box style={{ display: 'flex', flexDirection: 'row', alignItems: 'center', gap: '8px' }}>
            <FAIcon name="code-branch" fill="#FFFFFF" width={14} height={14} />
            <Text style={{ fontSize: '11px', color: 'rgba(255,255,255,0.9)' }}>Hermes: 自进化Agent + 模型路由 + 沙盒</Text>
          </Box>
          <Box style={{ display: 'flex', flexDirection: 'row', alignItems: 'center', gap: '8px' }}>
            <FAIcon name="network-wired" fill="#FFFFFF" width={14} height={14} />
            <Text style={{ fontSize: '11px', color: 'rgba(255,255,255,0.9)' }}>Clawx: 20+渠道网关 + 技能市场</Text>
          </Box>
          <Box style={{ display: 'flex', flexDirection: 'row', alignItems: 'center', gap: '8px' }}>
            <FAIcon name="plus-circle" fill="#06B6D4" width={14} height={14} />
            <Text style={{ fontSize: '11px', color: '#06B6D4', fontWeight: 'bold' }}>Hook+Loop增强: 事件总线 + 医疗知识图谱 + 合规层</Text>
          </Box>
        </Box>
      </Box>
      <Box style={{ display: 'flex', flexDirection: 'row', gap: '8px' }}>
        <Box style={{ flex: 1, padding: '12px', background: '#06B6D4', borderRadius: '10px', textAlign: 'center' }}>
          <Text style={{ fontSize: '28px', color: '#FFFFFF', fontWeight: 'bold' }}>6</Text>
          <Text style={{ fontSize: '11px', color: 'rgba(255,255,255,0.8)' }}>架构层级</Text>
        </Box>
        <Box style={{ flex: 1, padding: '12px', background: '#06B6D4', borderRadius: '10px', textAlign: 'center' }}>
          <Text style={{ fontSize: '28px', color: '#FFFFFF', fontWeight: 'bold' }}>200+</Text>
          <Text style={{ fontSize: '11px', color: 'rgba(255,255,255,0.8)' }}>模型路由</Text>
        </Box>
        <Box style={{ flex: 1, padding: '12px', background: '#06B6D4', borderRadius: '10px', textAlign: 'center' }}>
          <Text style={{ fontSize: '28px', color: '#FFFFFF', fontWeight: 'bold' }}>MCP</Text>
          <Text style={{ fontSize: '11px', color: 'rgba(255,255,255,0.8)' }}>协议标准</Text>
        </Box>
      </Box>
    </Box>
  </Box>
</Slide>
