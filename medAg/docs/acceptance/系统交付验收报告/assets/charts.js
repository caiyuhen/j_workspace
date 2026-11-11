/* 系统交付验收报告 — 图表渲染
   数据口径全部来自源码实测计数，不引入任何外部请求或远程资产。 */
(function () {
  if (typeof echarts === 'undefined') return;

  var css     = getComputedStyle(document.documentElement);
  var ACCENT  = css.getPropertyValue('--accent').trim();
  var ACCENT2 = css.getPropertyValue('--accent2').trim();
  var INK     = css.getPropertyValue('--ink').trim();
  var MUTED   = css.getPropertyValue('--muted').trim();
  var RULE    = css.getPropertyValue('--rule').trim();
  var BG2     = css.getPropertyValue('--bg2').trim();

  var FONT = 'InstrumentSans, "Microsoft YaHei", "Noto Sans CJK SC", sans-serif';
  var MONO = 'JetBrainsMono, Consolas, monospace';

  function baseTooltip(extra) {
    var t = {
      appendToBody: true,
      backgroundColor: '#ffffff',
      borderColor: RULE,
      borderWidth: 1,
      padding: [8, 12],
      textStyle: { color: INK, fontSize: 12.5, fontFamily: FONT }
    };
    if (extra) { for (var k in extra) { t[k] = extra[k]; } }
    return t;
  }

  function mount(id, option) {
    var el = document.getElementById(id);
    if (!el) return;
    var chart = echarts.init(el, null, { renderer: 'svg' });
    chart.setOption(option);
    window.addEventListener('resize', function () { chart.resize(); });
  }

  /* ---------- 图 1　各功能域 API 端点数量分布 ---------- */
  var domains = [
    ['交付物', 2], ['自动完成', 2], ['仪表盘', 2],
    ['Loop 迭代', 3], ['研究数据', 3], ['论文阅读/对比', 3], ['文献检索', 3],
    ['系统设置', 4], ['附件管理', 5], ['会话管理', 5],
    ['研究笔记', 6], ['模型配置', 6], ['Meta 分析', 6],
    ['CSR 生成', 7], ['项目管理', 7],
    ['GRADE 分级', 8], ['知识库', 8],
    ['认证·会员·后台', 18], ['扩展管理', 18]
  ];

  mount('chart-modules', {
    animation: false,
    grid: { left: 0, right: 44, top: 8, bottom: 4, containLabel: true },
    tooltip: baseTooltip({
      trigger: 'axis',
      axisPointer: { type: 'shadow', shadowStyle: { color: BG2 } },
      formatter: function (p) {
        return p[0].name + '：<strong>' + p[0].value + '</strong> 个端点';
      }
    }),
    xAxis: {
      type: 'value',
      max: 20,
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: MUTED, fontSize: 11.5, fontFamily: MONO },
      splitLine: { lineStyle: { color: RULE, type: 'dashed' } }
    },
    yAxis: {
      type: 'category',
      data: domains.map(function (d) { return d[0]; }),
      axisLine: { lineStyle: { color: RULE } },
      axisTick: { show: false },
      axisLabel: { color: INK, fontSize: 12.5, fontFamily: FONT }
    },
    series: [{
      type: 'bar',
      barWidth: '58%',
      data: domains.map(function (d) {
        return {
          value: d[1],
          itemStyle: { color: d[1] >= 18 ? ACCENT : ACCENT2, opacity: d[1] >= 18 ? 1 : 0.55 }
        };
      }),
      label: {
        show: true,
        position: 'right',
        color: MUTED,
        fontSize: 11.5,
        fontFamily: MONO
      }
    }]
  });

  /* ---------- 图 2　13 个分析函数在 service.py 中的代码定位图谱 ---------- */
  var baseMethods = [
    [697, 'analyze_continuous', '连续型'],
    [763, 'analyze_binary', '二分类'],
    [849, 'analyze_survival', '生存'],
    [964, 'analyze_count', '计数'],
    [1050, 'analyze_correlation', '相关'],
    [1124, 'analyze_multi_group', '多组比较']
  ];
  var newMethods = [
    [1401, 'analyze_logistic', 'Logistic 回归'],
    [1473, 'analyze_linreg', '线性回归'],
    [1538, 'analyze_ancova', 'ANCOVA'],
    [1625, 'analyze_cmh', 'CMH 分层'],
    [1766, 'analyze_mmrm', 'MMRM'],
    [2031, 'analyze_psm', '倾向评分匹配'],
    [2219, 'analyze_iptw', 'IPTW 加权']
  ];

  function toPoint(m) {
    return { value: [m[0], m[2]], name: m[1] };
  }

  var allLabels = baseMethods.concat(newMethods).map(function (m) { return m[2]; });

  mount('chart-methods', {
    animation: false,
    grid: { left: 0, right: 60, top: 34, bottom: 30, containLabel: true },
    legend: {
      top: 0,
      left: 0,
      itemWidth: 10,
      itemHeight: 10,
      textStyle: { color: MUTED, fontSize: 12, fontFamily: FONT },
      data: ['既有基础方法（697–1124 行）', '本轮补齐方法（1401–2219 行）']
    },
    tooltip: baseTooltip({
      trigger: 'item',
      formatter: function (p) {
        return '<span style="font-family:' + MONO + '">' + p.data.name + '()</span><br/>'
             + p.data.value[1] + '　·　定义起始行 <strong>' + p.data.value[0] + '</strong>';
      }
    }),
    xAxis: {
      type: 'value',
      name: 'service.py 行号',
      nameLocation: 'middle',
      nameGap: 26,
      nameTextStyle: { color: MUTED, fontSize: 11.5, fontFamily: FONT },
      min: 600,
      max: 2400,
      interval: 300,
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: MUTED, fontSize: 11.5, fontFamily: MONO },
      splitLine: { lineStyle: { color: RULE, type: 'dashed' } }
    },
    yAxis: {
      type: 'category',
      data: allLabels,
      axisLine: { lineStyle: { color: RULE } },
      axisTick: { show: false },
      axisLabel: { color: INK, fontSize: 12.5, fontFamily: FONT }
    },
    series: [
      {
        name: '既有基础方法（697–1124 行）',
        type: 'scatter',
        symbolSize: 13,
        itemStyle: { color: ACCENT },
        data: baseMethods.map(toPoint),
        markArea: {
          silent: true,
          itemStyle: { color: BG2 },
          data: [[{ xAxis: 697 }, { xAxis: 1124 }]]
        }
      },
      {
        name: '本轮补齐方法（1401–2219 行）',
        type: 'scatter',
        symbolSize: 13,
        itemStyle: { color: ACCENT2 },
        data: newMethods.map(toPoint),
        label: {
          show: true,
          position: 'right',
          color: MUTED,
          fontSize: 11,
          fontFamily: MONO,
          formatter: function (p) { return p.data.value[0]; }
        }
      }
    ]
  });

  /* ---------- 图 3　明确标注量化验证规模的缺陷族 ---------- */
  var fixes = [
    { name: '第 3 项 CSR 基线脱节', value: 14, unit: '个覆盖键（14/14 命中，0 失配）' },
    { name: '第 7 项 eCRF 部分脱耦', value: 6, unit: '个验证场景（全部断言绿）' },
    { name: '第 8 项 data_suitability', value: 74, unit: '项断言（全绿）' },
    { name: '第 9 项 data_management', value: 59, unit: '项断言（服务层/报告层/源码层）' }
  ];

  mount('chart-fix', {
    animation: false,
    grid: { left: 0, right: 52, top: 10, bottom: 26, containLabel: true },
    tooltip: baseTooltip({
      trigger: 'axis',
      axisPointer: { type: 'shadow', shadowStyle: { color: BG2 } },
      formatter: function (p) {
        var d = fixes[fixes.length - 1 - p[0].dataIndex];
        return d.name + '<br/><strong>' + d.value + '</strong> ' + d.unit;
      }
    }),
    xAxis: {
      type: 'value',
      name: '量化验证规模',
      nameLocation: 'middle',
      nameGap: 24,
      nameTextStyle: { color: MUTED, fontSize: 11.5, fontFamily: FONT },
      axisLine: { show: false },
      axisTick: { show: false },
      axisLabel: { color: MUTED, fontSize: 11.5, fontFamily: MONO },
      splitLine: { lineStyle: { color: RULE, type: 'dashed' } }
    },
    yAxis: {
      type: 'category',
      data: fixes.map(function (d) { return d.name; }).reverse(),
      axisLine: { lineStyle: { color: RULE } },
      axisTick: { show: false },
      axisLabel: { color: INK, fontSize: 12.5, fontFamily: FONT }
    },
    series: [{
      type: 'bar',
      barWidth: '46%',
      data: fixes.map(function (d) { return d.value; }).reverse(),
      itemStyle: { color: ACCENT },
      label: {
        show: true,
        position: 'right',
        color: MUTED,
        fontSize: 11.5,
        fontFamily: MONO
      }
    }]
  });
})();
