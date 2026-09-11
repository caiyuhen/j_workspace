/* 重构变更摘要 · 图表脚本
 * 约定：SVG 渲染、关闭动画、颜色一律从 CSS 变量读取、每个实例绑定 resize。
 * 数据来源：离线冒烟脚本 smoke_phase4.py 实测输出 + 删除脚本 delete_dead_code.py 输出 + pytest 汇总。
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

  var tip = { trigger: "item", appendToBody: true, borderColor: RULE, backgroundColor: "#fff",
              textStyle: { color: INK, fontFamily: FONT, fontSize: 13 } };
  var tipAxis = { trigger: "axis", appendToBody: true, borderColor: RULE, backgroundColor: "#fff",
                  axisPointer: { type: "shadow", shadowStyle: { color: BG2 } },
                  textStyle: { color: INK, fontFamily: FONT, fontSize: 13 } };

  var axisBase = {
    axisLine: { lineStyle: { color: RULE } },
    axisTick: { show: false },
    axisLabel: { color: MUTED, fontSize: 12 },
    splitLine: { lineStyle: { color: RULE, type: "dashed" } }
  };

  /* ---------------------------------------------------------------
   * 图 1 · 130 条硬编码 `##` 撞级点在三个 legacy 骨架中的分布
   * 数据来源：smoke_phase4.py 实测 —— SAP 28、CSR 64、RWE 38
   * ------------------------------------------------------------- */
  mount("chart-collide", {
    tooltip: Object.assign({}, tipAxis, {
      formatter: function (ps) {
        var p = ps[0];
        return p.name + "<br/><b>" + p.value + "</b> 条 <span style='color:" +
               MUTED + "'>（占 130 条的 " + (p.value / 130 * 100).toFixed(1) + "%）</span>";
      }
    }),
    grid: { left: 8, right: 56, top: 12, bottom: 8, containLabel: true },
    xAxis: Object.assign({ type: "value", name: "条", nameTextStyle: { color: MUTED } }, axisBase),
    yAxis: Object.assign({ type: "category",
      data: ["sap._legacy_template_sections", "csr._legacy_rwe_template_sections", "csr._legacy_csr_template_sections"] },
      axisBase, { splitLine: { show: false }, axisLabel: { color: INK, fontSize: 12.5, fontFamily: '"JetBrainsMono",monospace' } }),
    series: [{
      type: "bar",
      barWidth: "48%",
      data: [
        { value: 28, itemStyle: { color: ACCENT2 } },
        { value: 38, itemStyle: { color: ACCENT + "aa" } },
        { value: 64, itemStyle: { color: ACCENT } }
      ],
      label: { show: true, position: "right", color: INK, fontWeight: 700, fontSize: 13 }
    }]
  });

  /* ---------------------------------------------------------------
   * 图 2 · 删除的 466 行死代码按函数分布
   * 数据来源：delete_dead_code.py 输出 + 前序删除记录
   * ------------------------------------------------------------- */
  mount("chart-dead", {
    tooltip: Object.assign({}, tip, {
      formatter: function (p) {
        return p.name + "<br/><b>" + p.value + "</b> 行 <span style='color:" +
               MUTED + "'>（占 466 行的 " + (p.value / 466 * 100).toFixed(1) + "%）</span>";
      }
    }),
    legend: { bottom: 0, textStyle: { color: MUTED, fontSize: 12 }, itemWidth: 12, itemHeight: 12 },
    series: [{
      type: "pie",
      radius: ["44%", "70%"],
      center: ["50%", "44%"],
      itemStyle: { borderColor: "#fff", borderWidth: 2 },
      label: { formatter: "{b}\n{c} 行", color: INK, fontSize: 12, lineHeight: 17 },
      labelLine: { lineStyle: { color: RULE } },
      data: [
        { name: "protocol._legacy_template_sections", value: 255, itemStyle: { color: ACCENT } },
        { name: "csr._build_llm_prompt", value: 160, itemStyle: { color: ACCENT2 } },
        { name: "protocol._build_llm_prompt", value: 98, itemStyle: { color: ACCENT + "88" } },
        { name: "sap._build_llm_prompt", value: 51, itemStyle: { color: MUTED + "99" } }
      ]
    }]
  });

  /* ---------------------------------------------------------------
   * 图 3 · 三层验证通过项 / 失败项
   * 数据来源：py_compile（4 文件）、smoke_phase4.py（11 项 PASS）、pytest（166 passed in 5.17s）
   * ------------------------------------------------------------- */
  mount("chart-verify", {
    tooltip: tipAxis,
    legend: { bottom: 0, data: ["通过", "失败"], textStyle: { color: MUTED, fontSize: 12 }, itemWidth: 12, itemHeight: 12 },
    grid: { left: 8, right: 24, top: 16, bottom: 44, containLabel: true },
    xAxis: Object.assign({ type: "category", data: ["语法编译\npy_compile", "离线冒烟\nsmoke_phase4", "全量回归\npytest"] },
      axisBase, { splitLine: { show: false }, axisLabel: { color: INK, fontSize: 12, lineHeight: 16 } }),
    yAxis: Object.assign({ type: "log", min: 1, name: "项（对数刻度）", nameTextStyle: { color: MUTED } }, axisBase),
    series: [
      { name: "通过", type: "bar", barGap: "12%", barWidth: "30%",
        itemStyle: { color: OK },
        data: [4, 11, 166],
        label: { show: true, position: "top", color: INK, fontWeight: 700, fontSize: 12.5 } },
      { name: "失败", type: "bar", barWidth: "30%",
        itemStyle: { color: WARN },
        data: [
          { value: 1, label: { formatter: "0" } },
          { value: 1, label: { formatter: "0" } },
          { value: 1, label: { formatter: "0" } }
        ],
        label: { show: true, position: "top", color: MUTED, fontSize: 12.5 } }
    ]
  });
})();
