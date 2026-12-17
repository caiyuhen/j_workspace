(function () {
  var style = getComputedStyle(document.documentElement);
  var accent = style.getPropertyValue('--accent').trim();
  var accent2 = style.getPropertyValue('--accent2').trim();
  var ink = style.getPropertyValue('--ink').trim();
  var muted = style.getPropertyValue('--muted').trim();
  var rule = style.getPropertyValue('--rule').trim();
  var bg2 = style.getPropertyValue('--bg2').trim();
  var font = style.getPropertyValue('--font').trim();

  if (window.mermaid) {
    window.mermaid.initialize({
      startOnLoad: true,
      theme: 'base',
      securityLevel: 'loose',
      themeVariables: {
        primaryColor: bg2,
        primaryTextColor: ink,
        primaryBorderColor: accent,
        lineColor: muted,
        secondaryColor: bg2,
        tertiaryColor: bg2,
        fontFamily: font
      }
    });
  }

  function baseOption() {
    return {
      animation: false,
      textStyle: { fontFamily: font, color: ink },
      tooltip: {
        trigger: 'axis',
        appendToBody: true,
        backgroundColor: bg2,
        borderColor: rule,
        textStyle: { color: ink }
      },
      grid: { left: 12, right: 42, top: 24, bottom: 12, containLabel: true },
      xAxis: {
        type: 'value',
        axisLine: { lineStyle: { color: rule } },
        axisLabel: { color: muted },
        splitLine: { lineStyle: { color: rule } }
      },
      yAxis: {
        type: 'category',
        axisLine: { lineStyle: { color: rule } },
        axisTick: { show: false },
        axisLabel: { color: ink }
      }
    };
  }

  function initChart(id, optionFactory) {
    var el = document.getElementById(id);
    if (!el || !window.echarts) return;
    var chart = echarts.init(el, null, { renderer: 'svg' });
    chart.setOption(optionFactory());
    window.addEventListener('resize', function () { chart.resize(); });
  }

  initChart('chart-duration', function () {
    var option = baseOption();
    var rows = [
      { name: '结构化画像', median: 71.5, range: '70–76 秒' },
      { name: '方案生成', median: 144, range: '141–164 秒' },
      { name: '任务拆解', median: 321, range: '314–367 秒' }
    ];
    option.yAxis.data = rows.map(function (r) { return r.name; });
    option.tooltip.formatter = function (params) {
      var p = params[0];
      var r = rows[p.dataIndex];
      return r.name + '<br/>中位数：' + r.median + ' 秒<br/>范围：' + r.range;
    };
    option.series = [{
      type: 'bar',
      data: rows.map(function (r) { return r.median; }),
      barWidth: 24,
      itemStyle: { color: accent, borderRadius: [0, 4, 4, 0] },
      label: {
        show: true,
        position: 'right',
        color: ink,
        formatter: '{c} 秒'
      }
    }];
    return option;
  });

  initChart('chart-tests', function () {
    var option = baseOption();
    var rows = [
      { name: '会话删除', value: 5 },
      { name: '监测上下文', value: 4 },
      { name: '自动刷新', value: 11 },
      { name: '量表服务', value: 17 },
      { name: '监测服务', value: 17 },
      { name: '医生计划', value: 20 },
      { name: '每日打卡', value: 23 },
      { name: '开放接口', value: 57 }
    ];
    option.yAxis.data = rows.map(function (r) { return r.name; });
    option.tooltip.formatter = function (params) {
      var p = params[0];
      return p.name + '<br/>收集用例：' + p.value + ' 条';
    };
    option.series = [{
      type: 'bar',
      data: rows.map(function (r) { return r.value; }),
      barWidth: 18,
      itemStyle: {
        color: function (p) { return p.name === '开放接口' ? accent : accent2; },
        borderRadius: [0, 4, 4, 0]
      },
      label: { show: true, position: 'right', color: ink }
    }];
    return option;
  });
})();
