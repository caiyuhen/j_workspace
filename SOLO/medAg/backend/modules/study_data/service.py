"""
研究数据上传与核查服务

职责：
  1. 接收 CSV / Excel 研究数据，落盘到项目目录
  2. 按 eCRF 设计阶段产出的字段结构校验列名，指出缺失与多余列
  3. 输出数据核查报告：例数、分组人数、缺失值、异常值、重复编号
  4. 依 eCRF 字段生成空数据模板，供用户按格式填写

设计原则：只做核查与报告，绝不修改或填补用户数据。
"""
from __future__ import annotations

import re
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# 支持的数据文件后缀
SUPPORTED_SUFFIX = {".csv", ".xlsx", ".xls", ".xlsm", ".tsv"}


def _norm(s: Any) -> str:
    return re.sub(r"\s+", "", str(s or "")).lower()


def project_data_dir(project_name: str, project_id: Any) -> Path:
    """研究数据的存放目录（与交付物输出目录同级）"""
    from backend.config import settings

    safe = re.sub(r'[\\/:*?"<>|]', "_", str(project_name or "project"))
    d = settings.DATA_DIR / "study_data" / f"{safe}_P{project_id}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def find_uploaded_data(project_name: str, project_id: Any) -> Optional[str]:
    """
    查找该项目已上传的研究数据文件（取最新一个）。

    :return: 文件路径；未找到返回 None
    """
    try:
        d = project_data_dir(project_name, project_id)
    except Exception:
        return None
    files = [
        p for p in d.iterdir()
        if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIX
        and not p.name.startswith("~$")
        # 模板文件本身不算已上传数据
        and "数据模板" not in p.name
    ]
    if not files:
        return None
    files.sort(key=lambda p: p.stat().st_mtime)
    return str(files[-1])


# ============================================================
# 行级数据预览（供前端表格直接渲染）
# ============================================================
def _to_jsonable(v: Any) -> Any:
    """把 pandas / numpy 标量转换为可 JSON 序列化的值；缺失值统一转空串"""
    if v is None:
        return ""
    if isinstance(v, (str, bool)):
        return v
    # numpy 标量统一降级为 Python 原生类型
    if hasattr(v, "item"):
        try:
            v = v.item()
        except Exception:
            return str(v)
    if isinstance(v, float):
        if v != v:  # NaN
            return ""
        return v
    if isinstance(v, int):
        return v
    return str(v)


def preview_data(file_path: str, max_rows: int = 200) -> Dict[str, Any]:
    """
    读取数据文件的行级预览。

    audit_data 只产出聚合统计（例数、缺失率、异常值等），不含数据行；
    前端数据管理表格需要 columns + records 才能渲染，故单独提供本函数。
    绝不修改用户数据，只做读取与截断。

    :param file_path: 数据文件路径
    :param max_rows: 最多返回的数据行数
    :return: {"ok", "columns", "records", "n_total", "truncated", "error"?}
    """
    try:
        from backend.modules.statistical_analysis.service import load_dataframe
        import pandas as pd
    except Exception as exc:
        return {"ok": False, "error": f"数据解析依赖不可用：{exc}",
                "columns": [], "records": [], "n_total": 0, "truncated": False}

    try:
        df = load_dataframe(file_path)
    except Exception as exc:
        return {"ok": False, "error": f"数据载入失败：{exc}",
                "columns": [], "records": [], "n_total": 0, "truncated": False}

    if df is None or len(df) == 0:
        return {"ok": False, "error": "数据文件为空（无数据行）",
                "columns": [], "records": [], "n_total": 0, "truncated": False}

    columns = [str(c) for c in df.columns]
    n_total = int(len(df))
    sub = df.head(max_rows).copy()
    sub.columns = columns
    sub = sub.astype(object).where(pd.notna(sub), None)

    records: List[Dict[str, Any]] = []
    for row in sub.to_dict(orient="records"):
        records.append({str(k): _to_jsonable(v) for k, v in row.items()})

    return {
        "ok": True,
        "columns": columns,
        "records": records,
        "n_total": n_total,
        "truncated": n_total > len(records),
    }


# ============================================================
# 数据模板生成
# ============================================================
def build_data_template(
    ecrf_fields: List[Dict[str, Any]],
    baseline: Optional[Dict[str, Any]] = None,
    max_cols: int = 40,
) -> Tuple[List[str], List[str]]:
    """
    依 eCRF 字段结构生成数据模板的列名与填写说明。

    :return: (列名列表, 说明行列表)
    """
    bl = baseline or {}
    cols: List[str] = ["受试者编号"]
    notes: List[str] = ["受试者编号：唯一标识，如 S0001"]

    # 分组列：列名固定为「组别」，取值须与研究方案的组名一致
    groups = bl.get("groups") or []
    cols.append("组别")
    if groups:
        notes.append(f"组别：填写 {' 或 '.join(groups)}（须与研究方案一致）")
    else:
        notes.append("组别：填写分组名称（须与研究方案一致）")

    # 终点相关字段优先，其余按 eCRF 顺序补充
    seen = {_norm(c) for c in cols}
    prio: List[Dict[str, Any]] = []
    rest: List[Dict[str, Any]] = []
    for f in ecrf_fields or []:
        desc = str(f.get("description", ""))
        (prio if ("终点" in desc or "用于计算" in desc) else rest).append(f)

    for f in prio + rest:
        name = str(f.get("field_name", "")).strip()
        if not name or _norm(name) in seen:
            continue
        cols.append(name)
        seen.add(_norm(name))
        ftype = str(f.get("field_type", ""))
        hint = {"radio": "单选", "number": "数值", "date": "日期(YYYY-MM-DD)",
                "text": "文本", "checkbox": "多选"}.get(ftype, ftype or "文本")
        opts = f.get("options")
        if opts:
            hint += f"，可选：{'/'.join(str(o) for o in opts)}"
        rng = []
        if f.get("min") is not None:
            rng.append(f"≥{f['min']}")
        if f.get("max") is not None:
            rng.append(f"≤{f['max']}")
        if rng:
            hint += f"，范围 {' 且 '.join(rng)}"
        if f.get("required"):
            hint += "，必填"
        notes.append(f"{name}：{hint}")
        if len(cols) >= max_cols:
            break

    return cols, notes


def write_data_template(
    out_path: str, cols: List[str], notes: List[str],
    baseline: Optional[Dict[str, Any]] = None,
) -> Optional[str]:
    """把数据模板写为 Excel（含填写说明工作表）或 CSV"""
    p = Path(out_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    try:
        import pandas as pd

        if p.suffix.lower() in (".xlsx", ".xlsm"):
            bl = baseline or {}
            n = bl.get("sample_size_adjusted_total")
            with pd.ExcelWriter(p, engine="openpyxl") as xw:
                pd.DataFrame(columns=cols).to_excel(
                    xw, sheet_name="研究数据", index=False)
                info = [
                    ["项目", "说明"],
                    ["填写要求", "每行一例受试者，列名请勿修改"],
                    ["计划样本量", str(n) if n else "见研究方案"],
                    ["缺失值", "留空即可，请勿填写 NA / 无 等文字"],
                    ["", ""],
                    ["字段", "填写说明"],
                ] + [[x.split("：", 1)[0], x.split("：", 1)[-1]] for x in notes]
                pd.DataFrame(info[1:], columns=info[0]).to_excel(
                    xw, sheet_name="填写说明", index=False)
            return str(p)
        # CSV
        pd.DataFrame(columns=cols).to_csv(p, index=False, encoding="utf-8-sig")
        return str(p)
    except Exception as exc:
        logger.warning("生成数据模板失败: %s", exc)
        return None


# ============================================================
# 数据核查
# ============================================================
def audit_data(
    file_path: str,
    ecrf_fields: Optional[List[Dict[str, Any]]] = None,
    baseline: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    对上传数据执行核查，返回结构化报告。

    校验内容：列名与 eCRF 是否对应、例数与计划样本量差异、
    分组人数、缺失率、数值越界、重复受试者编号。
    """
    from backend.modules.statistical_analysis.service import (
        load_dataframe, detect_group_column,
    )

    try:
        df = load_dataframe(file_path)
    except Exception as exc:
        return {"ok": False, "error": f"数据载入失败：{exc}"}

    if df.empty:
        return {"ok": False, "error": "数据文件为空（无数据行）"}

    bl = baseline or {}
    issues: List[str] = []
    warnings: List[str] = []
    n_total = int(len(df))
    cols = [str(c) for c in df.columns]

    # ---- 分组列 ----
    gcol = detect_group_column(df, bl)
    group_counts: List[Dict[str, Any]] = []
    if not gcol:
        issues.append(
            "未能识别分组列。请确保数据中有一列表示组别（建议列名为「组别」），"
            f"当前列：{cols[:10]}"
        )
    else:
        vc = df[gcol].value_counts(dropna=True)
        group_counts = [{"group": str(k), "n": int(v)} for k, v in vc.items()]
        if len(group_counts) < 2:
            issues.append(f"分组列「{gcol}」中只有 {len(group_counts)} 组，无法做组间比较")
        # 与方案组名比对
        bl_groups = bl.get("groups") or []
        if bl_groups:
            data_g = {_norm(g["group"]) for g in group_counts}
            for g in bl_groups:
                if not any(_norm(g) in d or d in _norm(g) for d in data_g):
                    warnings.append(
                        f"研究方案中的组别「{g}」未在数据中出现，"
                        f"数据中的组别为：{[g2['group'] for g2 in group_counts]}"
                    )

    # ---- 例数与计划样本量 ----
    planned = bl.get("sample_size_adjusted_total")
    if planned:
        if n_total < planned * 0.8:
            warnings.append(
                f"实际例数 {n_total} 明显少于计划样本量 {planned}，"
                f"统计效能可能不足"
            )
        elif n_total > planned * 1.5:
            warnings.append(
                f"实际例数 {n_total} 显著多于计划样本量 {planned}，请确认数据范围"
            )

    # ---- 主要终点列 ----
    from backend.modules.statistical_analysis.service import (
        detect_endpoint_column,
    )
    ep_desc = bl.get("primary_endpoint") or ""
    ep_col = detect_endpoint_column(
        df, ep_desc, bl.get("primary_endpoint_type") or "")
    if ep_desc and not ep_col:
        issues.append(
            f"未能在数据中定位主要终点列。研究方案的主要终点为"
            f"「{ep_desc[:40]}」，请确认数据中包含对应列"
        )

    # ---- eCRF 字段对照 ----
    missing_fields: List[str] = []
    if ecrf_fields:
        cols_n = {_norm(c) for c in cols}
        for f in ecrf_fields:
            if not f.get("required"):
                continue
            name = str(f.get("field_name", "")).strip()
            if not name:
                continue
            nn = _norm(name)
            # 允许部分匹配（列名可能带单位或简写）
            if nn in cols_n:
                continue
            if any(nn in c or c in nn for c in cols_n):
                continue
            missing_fields.append(name)
        if missing_fields:
            warnings.append(
                f"以下 eCRF 必填字段未在数据中找到对应列（共 {len(missing_fields)} 个）："
                f"{missing_fields[:6]}"
            )

    # ---- 缺失值 ----
    missing_report: List[Dict[str, Any]] = []
    for c in cols:
        try:
            miss = int(df[c].isna().sum())
        except Exception:
            continue
        if miss:
            rate = miss / n_total
            missing_report.append({
                "column": c, "missing": miss, "rate": round(rate, 4),
            })
            if rate > 0.2:
                warnings.append(
                    f"列「{c}」缺失率 {rate*100:.1f}%（{miss}/{n_total}），"
                    f"超过 20%，可能影响分析结论"
                )
    missing_report.sort(key=lambda x: -x["rate"])

    # ---- 数值越界 ----
    out_of_range: List[Dict[str, Any]] = []
    if ecrf_fields:
        import pandas as pd
        by_name = {_norm(f.get("field_name", "")): f for f in ecrf_fields}
        for c in cols:
            f = by_name.get(_norm(c))
            if not f:
                continue
            lo, hi = f.get("min"), f.get("max")
            if lo is None and hi is None:
                continue
            s = pd.to_numeric(df[c], errors="coerce")
            bad = 0
            if lo is not None:
                bad += int((s < lo).sum())
            if hi is not None:
                bad += int((s > hi).sum())
            if bad:
                out_of_range.append({
                    "column": c, "count": bad, "min": lo, "max": hi,
                })
                warnings.append(
                    f"列「{c}」有 {bad} 个取值超出 eCRF 定义范围"
                    f"（{lo}~{hi}）"
                )

    # ---- 重复编号 ----
    dup_count = 0
    idcol = next(
        (c for c in cols
         if any(k in _norm(c) for k in ("受试者", "编号", "subjid", "subject"))),
        None,
    )
    if idcol:
        dup_count = int(df[idcol].duplicated().sum())
        if dup_count:
            issues.append(f"列「{idcol}」存在 {dup_count} 个重复的受试者编号")

    return {
        "ok": not issues,
        "file": file_path,
        "file_name": Path(file_path).name,
        "n_total": n_total,
        "n_columns": len(cols),
        "columns": cols,
        "group_column": gcol,
        "group_counts": group_counts,
        "endpoint_column": ep_col,
        "planned_sample_size": planned,
        "missing_report": missing_report[:15],
        "out_of_range": out_of_range,
        "duplicate_ids": dup_count,
        "missing_ecrf_fields": missing_fields,
        "issues": issues,
        "warnings": warnings,
    }


def format_audit_report(rep: Dict[str, Any]) -> str:
    """把核查结果渲染为 Markdown"""
    if rep.get("error"):
        return f"## 数据核查\n\n数据无法读取：{rep['error']}"

    L = ["## 数据核查报告", ""]
    L.append(f"**数据文件：** {rep['file_name']}")
    L.append("")
    L.append(f"**规模：** {rep['n_total']} 例 × {rep['n_columns']} 个字段")
    if rep.get("planned_sample_size"):
        L.append("")
        L.append(f"**计划样本量：** {rep['planned_sample_size']} 例")
    L.append("")

    if rep.get("group_counts"):
        L.append("### 分组人数")
        L.append("")
        L.append("| 组别 | 例数 |")
        L.append("| :--- | ---: |")
        for g in rep["group_counts"]:
            L.append(f"| {g['group']} | {g['n']} |")
        L.append("")

    if rep.get("endpoint_column"):
        L.append(f"**主要终点列：** `{rep['endpoint_column']}`")
        L.append("")

    if rep.get("missing_report"):
        L.append("### 缺失值情况")
        L.append("")
        L.append("| 字段 | 缺失例数 | 缺失率 |")
        L.append("| :--- | ---: | ---: |")
        for m in rep["missing_report"]:
            L.append(f"| {m['column']} | {m['missing']} | {m['rate']*100:.1f}% |")
        L.append("")
    else:
        L.append("**缺失值：** 无")
        L.append("")

    if rep.get("issues"):
        L.append("### 必须处理的问题")
        L.append("")
        for i, s in enumerate(rep["issues"], 1):
            L.append(f"{i}. {s}")
        L.append("")
    if rep.get("warnings"):
        L.append("### 需要关注的提示")
        L.append("")
        for i, s in enumerate(rep["warnings"], 1):
            L.append(f"{i}. {s}")
        L.append("")

    L.append(
        "**核查结论：** "
        + ("通过，可执行统计分析" if rep.get("ok")
           else "存在阻断性问题，请修正后重新上传")
    )
    return "\n".join(L)
