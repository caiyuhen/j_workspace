/* 本轮开发验收报告 · 图表脚本
 * 约定：SVG 渲染、关闭动画、颜色一律从 CSS 变量读取、每个实例绑定 resize。
 */
(function () {
  "use strict";

  if (typeof echarts === "undefined") return;

  var css = getComputedStyle(document.documentElement);
  function v(name, fallback) {
    var val = css.getPropertyValue(name);
    val = val ? val.trim() : "";
    return val || fallback;
  }

  var INK = v("--ink", "#0f2338");
  var MUTED = v("--muted", "#5f7488");
  var RULE = v("--rule", "#dbe6f2");
  var ACCENT = v("--accent", "#1668d6");
  var ACCENT2 = v("--accent2", "#0aa5a0");
  var OK = v("--ok", "#0f8a5f");
  var WARN = v("--warn", "#b8860b");
  var BG = v("--bg", "#ffffff");
  var BG2 = v("--bg2", "#f4f8fd");

  var FONT = '"PingFang SC","Microsoft YaHei","Noto Sans CJK SC",sans-serif';

  function mount(id, option) {
    var el = document.getElementById(id);
    if (!el) return null;
    var chart = echarts.init(el, null, { renderer: "svg" });
    option.animation = false;
    option.textStyle = { fontFamily: FONT, color: INK };
    chart.setOption(option);
    window.addEventListener("resize", function () {
      chart.resize();
    });
    return chart;
  }

  var axisBase = {
    axisLine: { lineStyle: { color: RULE } },
    axisTick: { show: false },
    axisLabel: { color: MUTED, fontSize: 12 },
    splitLine: { lineStyle: { color: RULE, type: "dashed" } }
  };

  /* ---------------------------------------------------------------
   * 图 1 · 主要终点效应量与 95% 置信区间（对数刻度，参考线 1.0）
   * 数据来源：统计分析实际输出 —— RR 0.250 [0.089, 0.704]、OR 0.196 [0.061, 0.630]
   * 实现：用 custom 系列画区间横线 + 点估计方块，避免依赖误差棒插件。
   * ------------------------------------------------------------- */
  var ciRows = [
    { name: "OR（比值比）", est: 0.196, lo: 0.061, hi: 0.630, color: ACCENT2 },
    { name: "RR（相对危险度）", est: 0.250, lo: 0.089, hi: 0.704, color: ACCENT }
  ];

  function renderCI(params, api) {
    var idx = api.value(0);
    var lo = api.coord([api.value(1), idx]);
    var hi = api.coord([api.value(2), idx]);
    var est = api.coord([api.value(3), idx]);
    var color = ciRows[idx].color;
    var cap = 9;
    return {
      type: "group",
      children: [
        {
          type: "line",
          shape: { x1: lo[0], y1: lo[1], x2: hi[0], y2: hi[1] },
          style: { stroke: color, lineWidth: 2 }
        },
        {
          type: "line",
          shape: { x1: lo[0], y1: lo[1] - cap, x2: lo[0], y2: lo[1] + cap },
          style: { stroke: color, lineWidth: 2 }
        },
        {
          type: "line",
          shape: { x1: hi[0], y1: hi[1] - cap, x2: hi[0], y2: hi[1] + cap },
          style: { stroke: color, lineWidth: 2 }
        },
        {
          type: "rect",
          shape: { x: est[0] - 6, y: est[1] - 6, width: 12, height: 12 },
          style: { fill: color, stroke: BG, lineWidth: 1.5 }
        }
      ]
    };
  }

  mount("chart-effect", {
    grid: { left: 130, right: 46, top: 34, bottom: 52 },
    tooltip: {
      trigger: "item",
      backgroundColor: BG,
      borderColor: RULE,
      textStyle: { color: INK, fontFamily: FONT },
      formatter: function (p) {
        var r = ciRows[p.value[0]];
        return (
          r.name +
          "<br/>点估计：" +
          r.est.toFixed(3) +
          "<br/>95% CI：[" +
          r.lo.toFixed(3) +
          ", " +
          r.hi.toFixed(3) +
          "]"
        );
      }
    },
    xAxis: Object.assign({}, axisBase, {
      type: "log",
      min: 0.05,
      max: 2,
      name: "效应量（对数刻度）",
      nameLocation: "middle",
      nameGap: 32,
      nameTextStyle: { color: MUTED, fontSize: 12 }
    }),
    yAxis: Object.assign({}, axisBase, {
      type: "category",
      data: ciRows.map(function (r) {
        return r.name;
      }),
      splitLine: { show: false },
      axisLabel: { color: INK, fontSize: 13 }
    }),
    series: [
      {
        type: "custom",
        renderItem: renderCI,
        encode: { x: [1, 2, 3], y: 0 },
        data: ciRows.map(function (r, i) {
          return [i, r.lo, r.hi, r.est];
        }),
        markLine: {
          silent: true,
          symbol: "none",
          label: {
            formatter: "无效应线 1.0",
            color: WARN,
            fontSize: 12,
            position: "insideEndTop"
          },
          lineStyle: { color: WARN, type: "dashed", width: 1.5 },
          data: [{ xAxis: 1 }]
        }
      }
    ]
  });

  /* ---------------------------------------------------------------
   * 图 2 · 三层验证通过项统计
   * 数据来源：表 5「三层验证证据明细」逐项计数
   * ------------------------------------------------------------- */
  var verifyRows = [
    { name: "第一层 · 离线渲染断言", value: 12, color: ACCENT },
    { name: "第二层 · HTTP 协议证据", value: 4, color: ACCENT2 },
    { name: "第三层 · 浏览器 DOM 证据", value: 5, color: OK }
  ];

  mount("chart-verify", {
    grid: { left: 168, right: 56, top: 30, bottom: 50 },
    tooltip: {
      trigger: "axis",
      axisPointer: { type: "shadow", shadowStyle: { color: BG2 } },
      backgroundColor: BG,
      borderColor: RULE,
      textStyle: { color: INK, fontFamily: FONT },
      formatter: function (ps) {
        return ps[0].name + "：" + ps[0].value + " 项通过 / 0 项失败";
      }
    },
    xAxis: Object.assign({}, axisBase, {
      type: "value",
      max: 14,
      name: "通过项数",
      nameLocation: "middle",
      nameGap: 30,
      nameTextStyle: { color: MUTED, fontSize: 12 }
    }),
    yAxis: Object.assign({}, axisBase, {
      type: "category",
      data: verifyRows.map(function (r) {
        return r.name;
      }),
      splitLine: { show: false },
      axisLabel: { color: INK, fontSize: 13 }
    }),
    series: [
      {
        type: "bar",
        barWidth: 22,
        data: verifyRows.map(function (r) {
          return { value: r.value, itemStyle: { color: r.color, borderRadius: [0, 4, 4, 0] } };
        }),
        label: {
          show: true,
          position: "right",
          color: MUTED,
          fontSize: 12,
          formatter: "{c} 项"
        }
      }
    ]
  });

  /* ---------------------------------------------------------------
   * 图 3 · 三档会员套餐折合月单价
   * 数据来源：backend/config.py MEMBERSHIP_PLANS
   * 月度 168 / 30 天；连续包月 158 / 30 天；包年 1280 / 365 天 ≈ 107 元每月
   * ------------------------------------------------------------- */
  var planRows = [
    { name: "月度会员\n168 元 / 30 天", value: 168, color: ACCENT },
    { name: "连续包月\n158 元 / 30 天", value: 158, color: ACCENT2 },
    { name: "包年会员\n1280 元 / 365 天", value: 107, color: OK }
  ];

  mount("chart-plan", {
    grid: { left: 62, right: 34, top: 34, bottom: 62 },
    tooltip: {
      trigger: "axis",
      axisPointer: { type: "shadow", shadowStyle: { color: BG2 } },
      backgroundColor: BG,
      borderColor: RULE,
      textStyle: { color: INK, fontFamily: FONT },
      formatter: function (ps) {
        return ps[0].name.replace("\n", " · ") + "<br/>折合月单价：约 " + ps[0].value + " 元";
      }
    },
    xAxis: Object.assign({}, axisBase, {
      type: "category",
      data: planRows.map(function (r) {
        return r.name;
      }),
      splitLine: { show: false },
      axisLabel: { color: INK, fontSize: 12, lineHeight: 17 }
    }),
    yAxis: Object.assign({}, axisBase, {
      type: "value",
      max: 190,
      name: "元 / 月",
      nameTextStyle: { color: MUTED, fontSize: 12 }
    }),
    series: [
      {
        type: "bar",
        barWidth: "42%",
        data: planRows.map(function (r) {
          return { value: r.value, itemStyle: { color: r.color, borderRadius: [4, 4, 0, 0] } };
        }),
        label: {
          show: true,
          position: "top",
          color: INK,
          fontSize: 13,
          fontWeight: "bold",
          formatter: "{c}"
        }
      }
    ]
  });
})();
