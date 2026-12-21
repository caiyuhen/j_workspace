"""
临床数据管理服务 (R014)

支持 5 种操作: upload / query / validate / lock / export
内置质控规则:
  - 范围检查 (数值字段超范围)
  - 逻辑检查 (如收缩压 > 舒张压, 年龄 ≥ 18)
  - 一致性检查 (必填字段重复一致性)
  - 缺失值检查 (必填字段为空)

使用类级内存存储, 不依赖外部数据库, 可独立运行。
"""
from typing import Any, Dict, List, Optional


def _to_dict(req: Any) -> Dict[str, Any]:
    if hasattr(req, "model_dump"):
        return req.model_dump()
    if isinstance(req, dict):
        return dict(req)
    if hasattr(req, "__dict__"):
        return vars(req)
    return {}


# ======================================================================
# 质控范围阈值
# ======================================================================
# 全局缺省阈值。**仅适用于成人受试者**：
# 原实现把这张表直接写死在 ``_validate`` 里，儿科研究上传真实数据时，
# 每一条记录的年龄（2-12 岁）、收缩压（80 mmHg 以下）都会被判为越界，
# 整批数据被判不合格。因此缺省值必须显式标注适用人群，并允许被
# 「项目配置」或「方案基线推导」覆盖。
#
# 体温下限取 35 ℃ 而非原先的 34 ℃：eCRF 生命体征域（``ecrf_design``
# 的 ``_vital_signs_fields``）录入范围是 35-42 ℃，两处不一致会出现
# 「录入端合法、质控端判异常」的自相矛盾，故统一到 eCRF 口径。
_DEFAULT_QC_RANGES: Dict[str, tuple] = {
    "年龄": (18, 90),
    "收缩压": (80, 250),
    "舒张压": (40, 150),
    "心率": (30, 220),
    "体温": (35, 42),
}

_DEFAULT_QC_POPULATION = "成人（18-90 岁）"

_DEFAULT_QC_SOURCE_NOTE = (
    f"全局缺省阈值，适用人群：{_DEFAULT_QC_POPULATION}。"
    "若为儿科、老年或其他特殊人群研究，请通过 qc_thresholds 显式指定，"
    "或提供含入排标准的 baseline 以自动推导。"
)


class DataManagementService:
    """临床数据管理服务 (内存存储)"""

    # 类级存储: {study_id: {"data": [...], "locked": bool, "fields": [...]}}
    _store: Dict[str, Dict[str, Any]] = {}

    def handle(self, req: Any) -> Dict[str, Any]:
        p = _to_dict(req)
        action = (p.get("action") or "").strip().lower()
        study_id = p.get("study_id") or "default_study"

        if action == "upload":
            return self._upload(study_id, p)
        elif action == "query":
            return self._query(study_id, p)
        elif action == "validate":
            return self._validate(study_id, p)
        elif action == "lock":
            return self._lock(study_id, p)
        elif action == "export":
            return self._export(study_id, p)
        else:
            return {
                "error": f"不支持的操作: {action}",
                "supported_actions": ["upload", "query", "validate", "lock", "export"],
            }

    # ------------------------------------------------------------------
    def _get_or_create(self, study_id: str) -> Dict[str, Any]:
        if study_id not in self._store:
            self._store[study_id] = {"data": [], "locked": False, "fields": []}
        return self._store[study_id]

    # ------------------------------------------------------------------
    # 质控阈值来源解析
    # ------------------------------------------------------------------
    def _resolve_qc_ranges(self, p: Dict[str, Any]) -> Dict[str, Any]:
        """按优先级解析质控范围阈值

        优先级：
          1. 项目/请求显式配置 ``qc_thresholds``（最高，可只覆盖部分字段）
          2. 方案基线 ``baseline`` 推导（从入排标准/研究人群提取年龄范围，
             再据此判定成人 / 儿科，套用相应的生命体征范围）
          3. 全局缺省 ``_DEFAULT_QC_RANGES``（仅适用成人，须标注适用人群）

        返回 ``{"ranges": {字段: (lo, hi)}, "source": str, "population": str}``。
        年龄范围推导与生命体征分档不在此处另造一套规则，而是复用
        ``ecrf_design`` 已经过验证的 ``_infer_age_range`` /
        ``_vital_signs_fields``，避免同一份阈值在两个模块里各写一遍而
        逐渐分叉（体温 34 ℃ / 35 ℃ 的历史不一致即由此产生）。
        """
        ranges: Dict[str, tuple] = {k: v for k, v in _DEFAULT_QC_RANGES.items()}
        population = _DEFAULT_QC_POPULATION
        source = _DEFAULT_QC_SOURCE_NOTE
        derived = False

        # (2) 基线推导
        baseline = p.get("baseline") or {}
        age_range: Dict[str, Any] = {}
        if isinstance(baseline, dict) and baseline:
            try:
                from backend.modules.ecrf_design.service import ECRFDesignService

                ecrf = ECRFDesignService()
                age_range = ecrf._infer_age_range(baseline) or {}
                if age_range:
                    age_min = age_range.get("min")
                    age_max = age_range.get("max")
                    if age_min is not None or age_max is not None:
                        ranges["年龄"] = (
                            age_min if age_min is not None else 0,
                            age_max if age_max is not None else 120,
                        )
                    # 生命体征范围复用 eCRF 的成人 / 儿科分档
                    for f in ecrf._vital_signs_fields(age_range):
                        name = f.get("field_name")
                        if name in ranges and f.get("min") is not None and f.get("max") is not None:
                            ranges[name] = (f["min"], f["max"])
                    population = age_range.get("source") or population
                    source = f"由方案基线推导（依据：{age_range.get('source') or '入排标准'}）"
                    derived = True
            except Exception:
                # 推导失败时保持全局缺省，不让质控整体不可用
                age_range = {}

        # (1) 显式配置优先级最高，可只覆盖部分字段
        overrides = p.get("qc_thresholds")
        applied_override: List[str] = []
        if isinstance(overrides, dict) and overrides:
            for field, bound in overrides.items():
                lo, hi = None, None
                if isinstance(bound, dict):
                    lo, hi = bound.get("min"), bound.get("max")
                elif isinstance(bound, (list, tuple)) and len(bound) == 2:
                    lo, hi = bound[0], bound[1]
                if self._is_number(lo) and self._is_number(hi):
                    ranges[str(field)] = (float(lo), float(hi))
                    applied_override.append(str(field))
            if applied_override:
                source = f"请求/项目显式配置 qc_thresholds（覆盖字段：{', '.join(applied_override)}）"
                if derived:
                    source += f"；其余沿用方案基线推导（依据：{age_range.get('source') or '入排标准'}）"
                else:
                    source += f"；其余沿用{_DEFAULT_QC_SOURCE_NOTE}"
                population = str(p.get("qc_population") or population)

        return {
            "ranges": ranges,
            "source": source,
            "population": population,
            "is_default": (not derived) and (not applied_override),
        }

    # ------------------------------------------------------------------
    # 1) 数据上传
    # ------------------------------------------------------------------
    def _upload(self, study_id: str, p: Dict[str, Any]) -> Dict[str, Any]:
        store = self._get_or_create(study_id)
        if store["locked"]:
            return {"status": "rejected", "message": f"研究 {study_id} 数据已锁定, 不可上传"}

        records: List[Dict[str, Any]] = p.get("data") or []
        if not records:
            return {"status": "error", "message": "未提供 data 数据"}

        # 记录字段元信息 (取第一条的字段作为参考)
        if not store["fields"] and records:
            store["fields"] = list(records[0].keys())

        store["data"].extend(records)
        return {
            "status": "success",
            "study_id": study_id,
            "uploaded_count": len(records),
            "total_count": len(store["data"]),
            "message": f"成功上传 {len(records)} 条记录",
        }

    # ------------------------------------------------------------------
    # 2) 数据查询
    # ------------------------------------------------------------------
    def _query(self, study_id: str, p: Dict[str, Any]) -> Dict[str, Any]:
        store = self._get_or_create(study_id)
        data = store["data"]
        limit = p.get("limit")
        offset = p.get("offset", 0)

        # 简单过滤条件 (字段相等匹配)
        filters = p.get("filters") or {}
        if filters:
            filtered = []
            for row in data:
                if all(row.get(k) == v for k, v in filters.items()):
                    filtered.append(row)
            data = filtered

        # 分页
        try:
            offset = int(offset)
        except (TypeError, ValueError):
            offset = 0
        if limit is not None:
            try:
                limit = int(limit)
                data = data[offset: offset + limit]
            except (TypeError, ValueError):
                pass
        else:
            data = data[offset:]

        return {
            "status": "success",
            "study_id": study_id,
            "count": len(data),
            "total_in_study": len(store["data"]),
            "locked": store["locked"],
            "data": data,
        }

    # ------------------------------------------------------------------
    # 3) 质控验证
    # ------------------------------------------------------------------
    def _validate(self, study_id: str, p: Dict[str, Any]) -> Dict[str, Any]:
        store = self._get_or_create(study_id)
        # 优先校验本次请求携带的记录（incoming records），否则回退到已上传存储。
        # 原实现只读 store["data"]，直接以 validate 提交数据时（未先 upload）会校验 0 条，
        # 导致所有规则统计恒为 0 —— 质控引擎形同虚设。
        incoming = p.get("data")
        data = incoming if isinstance(incoming, list) and incoming else store["data"]
        # 必填字段 (可由请求指定, 否则用记录字段, 最后回退首条记录键)
        required_fields = p.get("required_fields") or store["fields"] or (
            list(data[0].keys()) if data else []
        )

        # 质控范围阈值: 显式配置 → 方案基线推导 → 全局缺省 (不再写死成人区间)
        qc = self._resolve_qc_ranges(p)
        qc_ranges: Dict[str, tuple] = qc["ranges"]

        errors: List[Dict[str, Any]] = []
        warnings: List[Dict[str, Any]] = []
        rule_stats = {
            "range_check": 0, "logic_check": 0,
            "consistency_check": 0, "missing_check": 0,
        }

        for idx, row in enumerate(data, start=1):
            # (a) 缺失值检查
            for field in required_fields:
                val = row.get(field)
                if val is None or val == "" or val != val:  # NaN check
                    errors.append({
                        "record_index": idx,
                        "rule": "missing_check",
                        "field": field,
                        "message": f"必填字段 [{field}] 缺失",
                    })
                    rule_stats["missing_check"] += 1

            # (b) 范围检查: 逐字段套用已解析的阈值 (可能来自基线/项目配置)
            for _field, _bound in qc_ranges.items():
                self._range_check(row, _field, _bound[0], _bound[1], idx, errors, rule_stats)

            # (c) 逻辑检查: 收缩压 > 舒张压
            sbp = row.get("收缩压")
            dbp = row.get("舒张压")
            if self._is_number(sbp) and self._is_number(dbp) and float(sbp) <= float(dbp):
                errors.append({
                    "record_index": idx,
                    "rule": "logic_check",
                    "field": "收缩压/舒张压",
                    "message": f"收缩压({sbp}) 应大于 舒张压({dbp})",
                })
                rule_stats["logic_check"] += 1

            # (d) 一致性检查: 同一受试者编号不应重复
            sid = row.get("受试者编号")
            if sid is not None:
                cnt = sum(1 for r in data if r.get("受试者编号") == sid)
                if cnt > 1:
                    warnings.append({
                        "record_index": idx,
                        "rule": "consistency_check",
                        "field": "受试者编号",
                        "message": f"受试者编号 [{sid}] 出现 {cnt} 次, 可能存在重复",
                    })
                    rule_stats["consistency_check"] += 1

        valid = len(errors) == 0
        return {
            "status": "success",
            "study_id": study_id,
            "records_checked": len(data),
            "valid": valid,
            "error_count": len(errors),
            "warning_count": len(warnings),
            "rule_statistics": rule_stats,
            "errors": errors,
            "warnings": warnings,
            # 阈值来源与适用人群必须随结果一同返回:
            # 报告层只能引用这里的真实取值, 不得自行编造质控规则或指标
            "qc_threshold_source": qc["source"],
            "qc_population": qc["population"],
            "qc_thresholds_applied": {k: [v[0], v[1]] for k, v in qc_ranges.items()},
            "qc_thresholds_is_default": qc["is_default"],
            "qc_rules_applied": [
                "范围检查 (range_check)",
                "逻辑检查 (logic_check)",
                "一致性检查 (consistency_check)",
                "缺失值检查 (missing_check)",
            ],
            "message": "数据质控验证完成" if valid else f"发现 {len(errors)} 处错误, 请修正后重试",
        }

    # ------------------------------------------------------------------
    # 4) 数据锁定
    # ------------------------------------------------------------------
    def _lock(self, study_id: str, p: Dict[str, Any]) -> Dict[str, Any]:
        store = self._get_or_create(study_id)
        action = p.get("lock_action", "lock")
        if action == "unlock":
            store["locked"] = False
            return {"status": "success", "study_id": study_id, "locked": False,
                    "message": f"研究 {study_id} 数据已解锁"}
        store["locked"] = True
        return {
            "status": "success",
            "study_id": study_id,
            "locked": True,
            "record_count": len(store["data"]),
            "message": f"研究 {study_id} 数据已锁定, 不可再修改",
        }

    # ------------------------------------------------------------------
    # 5) 数据导出
    # ------------------------------------------------------------------
    def _export(self, study_id: str, p: Dict[str, Any]) -> Dict[str, Any]:
        store = self._get_or_create(study_id)
        fmt = (p.get("format") or "json").lower()
        data = store["data"]

        if fmt == "csv":
            csv_text = self._to_csv(data)
            return {
                "status": "success",
                "study_id": study_id,
                "format": "csv",
                "record_count": len(data),
                "csv": csv_text,
            }
        elif fmt == "xlsx":
            return {
                "status": "success",
                "study_id": study_id,
                "format": "xlsx",
                "record_count": len(data),
                "data": data,
                "message": "XLSX 导出请使用前端转换, 此处返回 JSON 数据",
            }
        else:  # json
            return {
                "status": "success",
                "study_id": study_id,
                "format": "json",
                "record_count": len(data),
                "data": data,
            }

    # ------------------------------------------------------------------
    # 辅助方法
    # ------------------------------------------------------------------
    @staticmethod
    def _is_number(v: Any) -> bool:
        try:
            float(v)
            return True
        except (TypeError, ValueError):
            return False

    @staticmethod
    def _range_check(row: Dict[str, Any], field: str, lo: float, hi: float,
                     idx: int, errors: List[Dict[str, Any]],
                     rule_stats: Dict[str, int]):
        v = row.get(field)
        # 空值交由缺失值检查处理, 此处跳过
        if v is None or v == "" or v != v:
            return
        if not DataManagementService._is_number(v):
            # 数值字段出现非数值内容 → 类型错误 (计入 range_check)
            errors.append({
                "record_index": idx,
                "rule": "range_check",
                "field": field,
                "message": f"{field}={v!r} 类型错误, 无法解析为数值",
            })
            rule_stats["range_check"] += 1
            return
        fv = float(v)
        if fv < lo or fv > hi:
            errors.append({
                "record_index": idx,
                "rule": "range_check",
                "field": field,
                "message": f"{field}={fv} 超出合理范围 [{lo}, {hi}]",
            })
            rule_stats["range_check"] += 1

    @staticmethod
    def _to_csv(data: List[Dict[str, Any]]) -> str:
        if not data:
            return ""
        headers = list(data[0].keys())
        lines = [",".join(headers)]
        for row in data:
            lines.append(",".join(str(row.get(h, "")) for h in headers))
        return "\n".join(lines)
