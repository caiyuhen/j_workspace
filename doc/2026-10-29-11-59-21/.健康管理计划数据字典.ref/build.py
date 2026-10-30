# -*- coding: utf-8 -*-
"""生成《健康管理计划数据字典》Excel：列出 17 张表、全部字段（类型/可空/约束/说明）。"""
import os

try:
    import openpyxl
except ImportError:
    import subprocess, sys
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "openpyxl>=3.1.0"])
    import openpyxl

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

OUT = r"D:/workspace/doc/2026-10-29-11-59-21/健康管理计划数据字典.xlsx"
TITLE = "健康管理计划数据字典"

# ---------- 配色（商务蓝） ----------
def xl_color(css_hex: str) -> str:
    value = css_hex.removeprefix("#").upper()
    if len(value) != 6:
        raise ValueError(f"Expected #RRGGBB, got: {css_hex}")
    return "FF" + value

XL_HEADER_BG = xl_color("#4472C4")
XL_HEADER_FONT = xl_color("#FFFFFF")
XL_TITLE_FONT = xl_color("#1F3864")
XL_BORDER = xl_color("#BFBFBF")
XL_ZEBRA = xl_color("#F2F6FC")

thin = Side(style="thin", color=XL_BORDER)
border = Border(left=thin, right=thin, top=thin, bottom=thin)

# ---------- 数据：表名, 字段名, 数据类型, 可空, 默认值/约束, 说明 ----------
HEADERS = ["表名", "字段名", "数据类型", "可空", "默认值/约束", "说明"]
ROWS = [
    # health_plan
    ("health_plan", "id", "UUID", "否", "PK，default gen_random_uuid()", "计划唯一标识"),
    ("health_plan", "patient_id", "UUID", "否", "建议新增：FK→患者主数据", "患者ID（原JSON/Schema未含，建议补充以关联患者）"),
    ("health_plan", "title", "VARCHAR(120)", "否", "—", "计划标题"),
    ("health_plan", "status", "plan_status(enum)", "否", "default DRAFT", "计划状态：DRAFT/CONFIRMED/ACTIVE/ARCHIVED（草稿/已确认/执行中/归档）"),
    ("health_plan", "confirmation", "confirmation_status(enum)", "否", "default PENDING", "医护确认状态：PENDING/CONFIRMED/REJECTED（待确认/已确认/已驳回）"),
    ("health_plan", "version", "VARCHAR(20)", "否", "default 'draft'", "版本号"),
    ("health_plan", "note", "TEXT", "是", "—", "备注说明"),
    ("health_plan", "baseline_trend", "TEXT", "是", "—", "近期趋势说明（原 recentTrend，计划级）"),
    ("health_plan", "created_at", "TIMESTAMPTZ", "否", "default now()", "创建时间"),
    ("health_plan", "updated_at", "TIMESTAMPTZ", "否", "default now()（触发器维护）", "更新时间"),
    # baseline_metric
    ("baseline_metric", "id", "BIGSERIAL", "否", "PK", "自增主键"),
    ("baseline_metric", "plan_id", "UUID", "否", "FK→health_plan(id) ON DELETE CASCADE", "关联计划"),
    ("baseline_metric", "code", "VARCHAR(40)", "否", "UNIQUE(plan_id, code)", "指标编码：GLU_FASTING/HBAC1C/BP/BMI"),
    ("baseline_metric", "name", "VARCHAR(60)", "否", "—", "指标名称"),
    ("baseline_metric", "value", "NUMERIC(10,3)", "是", "—", "单值指标（血压为 NULL）"),
    ("baseline_metric", "systolic", "INTEGER", "是", "—", "收缩压（仅血压使用）"),
    ("baseline_metric", "diastolic", "INTEGER", "是", "—", "舒张压（仅血压使用）"),
    ("baseline_metric", "unit", "VARCHAR(20)", "是", "—", "单位：mmol/L、%、mmHg、kg/m²"),
    ("baseline_metric", "reference_range", "VARCHAR(40)", "是", "—", "参考范围"),
    ("baseline_metric", "status", "VARCHAR(20)", "是", "—", "状态（偏高/超重，保留原始中文）"),
    # diagnosis
    ("diagnosis", "id", "BIGSERIAL", "否", "PK", "自增主键"),
    ("diagnosis", "plan_id", "UUID", "否", "FK→health_plan(id) CASCADE", "关联计划"),
    ("diagnosis", "disease", "VARCHAR(120)", "否", "—", "诊断疾病名称"),
    ("diagnosis", "detail", "TEXT", "是", "—", "诊断详情（病程、分级等）"),
    # lifestyle_inventory
    ("lifestyle_inventory", "id", "BIGSERIAL", "否", "PK", "自增主键"),
    ("lifestyle_inventory", "plan_id", "UUID", "否", "FK→health_plan(id) CASCADE", "关联计划"),
    ("lifestyle_inventory", "category", "VARCHAR(40)", "否", "—", "类别（饮食/运动/作息）"),
    ("lifestyle_inventory", "finding", "TEXT", "是", "—", "现状发现"),
    ("lifestyle_inventory", "issue", "TEXT", "是", "—", "存在问题"),
    # risk_item
    ("risk_item", "id", "BIGSERIAL", "否", "PK", "自增主键"),
    ("risk_item", "plan_id", "UUID", "否", "FK→health_plan(id) CASCADE", "关联计划"),
    ("risk_item", "level", "risk_level(enum)", "否", "—", "风险等级：HIGH/MEDIUM/LOW（高/中/低）"),
    ("risk_item", "risk_text", "TEXT", "否", "—", "风险描述"),
    # goal
    ("goal", "id", "BIGSERIAL", "否", "PK", "自增主键"),
    ("goal", "plan_id", "UUID", "否", "FK→health_plan(id) CASCADE", "关联计划"),
    ("goal", "goal_code", "VARCHAR(20)", "否", "—", "目标编号（ST-1/MS-2/ML-1/LT-3）"),
    ("goal", "phase", "goal_phase(enum)", "否", "—", "阶段：SHORT_TERM/MID_SHORT_TERM/MID_LONG_TERM/LONG_TERM"),
    ("goal", "type", "goal_type(enum)", "否", "—", "类型：BEHAVIORAL/MEASURABLE/SCREENING"),
    ("goal", "category", "VARCHAR(40)", "是", "—", "类别（用药与监测/血糖/运动…）"),
    ("goal", "description", "TEXT", "否", "—", "目标描述"),
    # goal_target
    ("goal_target", "id", "BIGSERIAL", "否", "PK", "自增主键"),
    ("goal_target", "goal_id", "BIGINT", "否", "FK→goal(id) CASCADE", "关联目标"),
    ("goal_target", "metric", "VARCHAR(60)", "否", "—", "量化指标名称"),
    ("goal_target", "code", "VARCHAR(40)", "是", "—", "指标编码（可空）"),
    ("goal_target", "operator", "comparison_operator(enum)", "是", "—", "比较运算符：< / <= / > / >= / ="),
    ("goal_target", "value", "NUMERIC(12,3)", "是", "—", "目标值"),
    ("goal_target", "unit", "VARCHAR(20)", "是", "—", "单位"),
    # disease_intervention
    ("disease_intervention", "id", "BIGSERIAL", "否", "PK，UNIQUE(plan_id)", "自增主键"),
    ("disease_intervention", "plan_id", "UUID", "否", "FK CASCADE，UNIQUE（1:1）", "关联计划（一对一）"),
    ("disease_intervention", "module", "VARCHAR(40)", "否", "—", "模块名（疾病干预）"),
    ("disease_intervention", "drug", "VARCHAR(120)", "是", "—", "药物（二甲双胍）"),
    ("disease_intervention", "dose", "VARCHAR(40)", "是", "—", "剂量"),
    ("disease_intervention", "frequency", "VARCHAR(40)", "是", "—", "用药频次"),
    ("disease_intervention", "reminder", "TEXT", "是", "—", "提醒方式"),
    ("disease_intervention", "review_cycle", "TEXT", "是", "—", "复评周期"),
    # nutrition_rule
    ("nutrition_rule", "id", "BIGSERIAL", "否", "PK", "自增主键"),
    ("nutrition_rule", "plan_id", "UUID", "否", "FK→health_plan(id) CASCADE", "关联计划"),
    ("nutrition_rule", "item", "VARCHAR(40)", "否", "—", "项目（主食/蔬菜/食盐）"),
    ("nutrition_rule", "rule", "VARCHAR(60)", "是", "—", "规则描述（低GI）"),
    ("nutrition_rule", "operator", "comparison_operator(enum)", "是", "—", "比较运算符（阈值类）"),
    ("nutrition_rule", "value", "NUMERIC(12,3)", "是", "—", "阈值"),
    ("nutrition_rule", "unit", "VARCHAR(20)", "是", "—", "单位（g/日）"),
    # exercise_plan
    ("exercise_plan", "id", "BIGSERIAL", "否", "PK，UNIQUE(plan_id)", "自增主键"),
    ("exercise_plan", "plan_id", "UUID", "否", "FK CASCADE，UNIQUE（1:1）", "关联计划（一对一）"),
    ("exercise_plan", "module", "VARCHAR(40)", "否", "—", "模块名（运动规划）"),
    ("exercise_plan", "type", "VARCHAR(40)", "是", "—", "运动类型（步行）"),
    ("exercise_plan", "timing", "VARCHAR(40)", "是", "—", "运动时间"),
    ("exercise_plan", "frequency", "VARCHAR(40)", "是", "—", "频率"),
    ("exercise_plan", "duration_min", "INTEGER", "是", "—", "时长（分钟）"),
    ("exercise_plan", "split_option", "TEXT", "是", "—", "拆分方案"),
    # psychology_routine
    ("psychology_routine", "id", "BIGSERIAL", "否", "PK，UNIQUE(plan_id)", "自增主键"),
    ("psychology_routine", "plan_id", "UUID", "否", "FK CASCADE，UNIQUE（1:1）", "关联计划（一对一）"),
    ("psychology_routine", "module", "VARCHAR(40)", "否", "—", "模块名（心理与作息）"),
    ("psychology_routine", "sleep_before", "VARCHAR(10)", "是", "—", "就寝时间（23:00）"),
    ("psychology_routine", "relaxation", "TEXT", "是", "—", "放松训练安排"),
    ("psychology_routine", "family_support", "TEXT", "是", "—", "家庭支持"),
    # predictive_intervention
    ("predictive_intervention", "id", "BIGSERIAL", "否", "PK", "自增主键"),
    ("predictive_intervention", "plan_id", "UUID", "否", "FK→health_plan(id) CASCADE", "关联计划"),
    ("predictive_intervention", "type", "VARCHAR(60)", "否", "—", "干预类型（低血糖风险预测/天气适应性调整）"),
    ("predictive_intervention", "action", "TEXT", "否", "—", "干预动作"),
    # routine_recording_weekly
    ("routine_recording_weekly", "id", "BIGSERIAL", "否", "PK", "自增主键"),
    ("routine_recording_weekly", "plan_id", "UUID", "否", "FK→health_plan(id) CASCADE", "关联计划"),
    ("routine_recording_weekly", "seq", "SMALLINT", "否", "—", "顺序号"),
    ("routine_recording_weekly", "item", "TEXT", "否", "—", "周记录项"),
    # monthly_metric
    ("monthly_metric", "id", "BIGSERIAL", "否", "PK", "自增主键"),
    ("monthly_metric", "plan_id", "UUID", "否", "FK→health_plan(id) CASCADE", "关联计划"),
    ("monthly_metric", "metric", "VARCHAR(60)", "否", "—", "月度监测指标"),
    ("monthly_metric", "code", "VARCHAR(40)", "是", "—", "指标编码（GLU_FASTING/BP/WEIGHT）"),
    # dynamic_adjustment
    ("dynamic_adjustment", "id", "BIGSERIAL", "否", "PK，UNIQUE(plan_id)", "自增主键"),
    ("dynamic_adjustment", "plan_id", "UUID", "否", "FK CASCADE，UNIQUE（1:1）", "关联计划（一对一）"),
    ("dynamic_adjustment", "principle", "TEXT", "是", "—", "动态调整原则"),
    # dynamic_adjustment_basis
    ("dynamic_adjustment_basis", "id", "BIGSERIAL", "否", "PK", "自增主键"),
    ("dynamic_adjustment_basis", "plan_id", "UUID", "否", "FK→health_plan(id) CASCADE", "关联计划"),
    ("dynamic_adjustment_basis", "basis_text", "TEXT", "否", "—", "调整依据（任务完成度/指标趋势）"),
    # assessment_trigger
    ("assessment_trigger", "id", "BIGSERIAL", "否", "PK，UNIQUE(plan_id)", "自增主键"),
    ("assessment_trigger", "plan_id", "UUID", "否", "FK CASCADE，UNIQUE（1:1）", "关联计划（一对一）"),
    ("assessment_trigger", "trigger", "VARCHAR(60)", "是", "—", "触发条件（plan-assess 七维评估）"),
    ("assessment_trigger", "action", "TEXT", "是", "—", "触发动作"),
]

# ---------- 建表 ----------
wb = Workbook()
ws = wb.active
ws.title = "数据字典"

# 标题行（第1行，合并居中）
ws.merge_cells("A1:F1")
c = ws["A1"]
c.value = TITLE
c.font = Font(name="Microsoft YaHei", size=14, bold=True, color=XL_TITLE_FONT)
c.alignment = Alignment(horizontal="center", vertical="center")
ws.row_dimensions[1].height = 28

# 表头行（第2行）
for j, h in enumerate(HEADERS, start=1):
    cell = ws.cell(row=2, column=j, value=h)
    cell.font = Font(name="Microsoft YaHei", bold=True, color=XL_HEADER_FONT)
    cell.fill = PatternFill("solid", fgColor=XL_HEADER_BG)
    cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    cell.border = border

# 数据行（第3行起）
for i, row in enumerate(ROWS, start=3):
    zebra = (i % 2 == 1)
    for j, val in enumerate(row, start=1):
        cell = ws.cell(row=i, column=j, value=val)
        cell.border = border
        cell.font = Font(name="Microsoft YaHei", size=10)
        cell.alignment = Alignment(vertical="center", wrap_text=True,
                                   horizontal="center" if j in (4,) else "left")
        if zebra:
            cell.fill = PatternFill("solid", fgColor=XL_ZEBRA)

# 列宽
widths = {"A": 22, "B": 22, "C": 26, "D": 8, "E": 36, "F": 50}
for col, w in widths.items():
    ws.column_dimensions[col].width = w

# 冻结表头 + 筛选
ws.freeze_panes = "A3"
ws.auto_filter.ref = f"A2:F{2 + len(ROWS)}"

# 写入 OOXML 标题
wb.properties.title = TITLE

wb.save(OUT)
print("saved:", OUT, "rows:", len(ROWS))
