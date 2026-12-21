"""
科研项目自动完成服务
根据项目信息自动生成全流程交付物，并对每个交付物执行 Loop 质量检查。

工作流程：
1. 获取项目信息（名称、专科、研究类型、描述）
2. 按顺序生成各阶段交付物：
   文献检索 -> 研究方案 -> 样本量计算 -> eCRF设计 -> 标书撰写 -> SAP生成 -> CSR生成
3. 对每个交付物执行 LoopChecker 质量检查
4. 检查未通过的交付物标记为"需重新生成"
5. 返回总体完成报告

依赖说明：
- 依赖 HookLoopEngine（用于处理各阶段请求）和 LoopChecker（用于质量检查）
- 通过 ProjectService 获取项目信息
- 可独立导入，不产生循环依赖
"""
import asyncio
import logging
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from backend.core.engine import HookLoopEngine
from backend.core.loop_checker import LoopChecker, LLM_SUPPLEMENT_DIM_THRESHOLD
from backend.core.deliverable_storage import save_deliverable, get_project_output_dir

# ---- 等待计时（Fail-Safe：导入失败时使用 dummy ctx，绝不对 AutoComplete 流程产生副作用）----
try:
    from backend.core.performance.wait_timer import (
        measure_wait_ctx as _ac_mw_ctx,
        measure_wait as _ac_mw_deco,
    )  # type: ignore
except Exception:  # pragma: no cover
    from contextlib import asynccontextmanager as _ac_acl  # noqa: F401

    @_ac_acl
    async def _ac_mw_ctx(category, subpath=None):  # type: ignore[no-redef]
        class _D:
            extra: dict = {}
            duration_ms: int = 0
            status: str = "idle"
        yield _D()

    def _ac_mw_deco(category, subpath=None, capture_exc=True):  # type: ignore[no-redef]
        def _wrap(fn):
            return fn
        return _wrap


def _norm_key(s: Any) -> str:
    """归一化字段名用于去重比对（忽略空白与大小写）"""
    return re.sub(r"\s+", "", str(s or "")).lower()


logger = logging.getLogger(__name__)

# ============================================================
# 生成超时阀值（秒）
#
# 长文档模块的模板大纲深（研究方案 51 条 / SAP 66 条 / CSR 104 条），
# 提示词要求逐条展开全部子节，LLM 单次生成耗时显著更长，
# 因此单独放宽阀值，避免必然超时被判 0 分。
#
# 其中数据源适用性评估采用「逐章调用」策略（7 章各调一次 LLM），
# 累计耗时约为单次调用的数倍。实测 420s 会在该阶段超时，
# 故放宽至 900s。若仍超时则回退到模板降级内容（见 _fallback_content），
# 保证该阶段有结构完整的交付物而非空内容。
# ============================================================
DEFAULT_GEN_TIMEOUT = 120
LONG_DOC_TIMEOUT = 900
# 文献检索需串联「检索词翻译（可能走 LLM）→ PubMed 联网检索 → 去重与摘要」，
# 联网环节本身有 15s 超时且可能重试，120s 过紧会让整阶段超时且不落盘。
MEDIUM_GEN_TIMEOUT = 300
MEDIUM_DOC_MODULES = {
    "literature_search",
}
LONG_DOC_MODULES = {
    "protocol_generation",
    "sap_generation",
    "csr_generation",
    "proposal_writing",
    # 数据管理计划/数据治理计划为 12~13 章的完整文档，同属长文档
    "data_plan",
    # 数据源适用性评估为 7 章，含多张逐项核对表格
    "data_suitability",
}


# ============================================================
# 交付物质量「目标分」与自动补充闭环
# ============================================================
# LoopChecker 的 overall_passed 只回答「是否通过」（总分 ≥ PASS_THRESHOLD=70）。
# 需求要求交付物持续补充到「优秀」：故引入目标分——只要综合评分低于目标分且 LLM 可用，
# 就依据质检 issues 继续重新生成/补充，并始终保留历次最优结果，
# 直到达到目标分或耗尽补充轮次上限（DELIVERABLE_IMPROVE_MAX_ROUNDS）。
# 「是否通过」（阶段状态 completed/failed）仍以 overall_passed 为准，
# 目标分只驱动「补充」这一额外动作，不改变既有通过口径。
DELIVERABLE_TARGET_SCORE = 96.0
DELIVERABLE_IMPROVE_MAX_ROUNDS = 3
# 必须收敛到满分的质检维度：这些维度即便不阻断「通过」（其最低达标分低于 100），
# 也要求补充到 100 分才算达标。目前仅「LLM补充」——它给出的是可执行的
# 「待补充内容」清单（suggestions），逐条落实即可满分。
DELIVERABLE_PERFECT_CHECKS = ("llm_supplement_check",)


def gen_timeout_for(module: str) -> int:
    """单个交付物阶段的生成超时阀值（按文档体量分档）。"""
    if module in LONG_DOC_MODULES:
        return LONG_DOC_TIMEOUT
    if module in MEDIUM_DOC_MODULES:
        return MEDIUM_GEN_TIMEOUT
    return DEFAULT_GEN_TIMEOUT


def check_timeout_for(content_len: int) -> float:
    """质检超时阀值：长文档的 LLM 增强检查耗时随正文长度增长。"""
    return 60.0 if content_len < 4000 else 180.0


def perfect_check_scores(loop_result: Optional[Dict[str, Any]]) -> Dict[str, float]:
    """返回「要求满分」维度（DELIVERABLE_PERFECT_CHECKS）的当前得分。

    未真实执行（skipped，如 LLM 不可用/调用失败的回填分支）的维度不计入，
    避免把它们回填的占位分当成真实得分、造成「已达满分」的误判。
    """
    scores: Dict[str, float] = {}
    for chk in (loop_result or {}).get("checks", []) or []:
        name = chk.get("name", "")
        if name in DELIVERABLE_PERFECT_CHECKS and not chk.get("skipped"):
            scores[name] = float(chk.get("score", 0.0) or 0.0)
    return scores


def unmet_target_count(loop_result: Optional[Dict[str, Any]], composite: float) -> int:
    """统计「尚未达标的目标项」数量，为 0 表示全部达标。

    综合分未达目标分（DELIVERABLE_TARGET_SCORE）记 1 项，
    每个未达 100% 的「要求满分」子维度各记 1 项。
    """
    unmet = 0 if composite >= DELIVERABLE_TARGET_SCORE else 1
    unmet += len(llm_supplement_dim_gaps(loop_result))
    return unmet


def llm_supplement_dim_status(
    loop_result: Optional[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """返回「LLM补充」各子维度的循环校验明细（含通过状态）。

    子维度明细由 LoopChecker._check_llm_supplement 写入 checks[i].dimensions，
    形如 {"factuality": {"label","score","weight","threshold","passed"}, ...}。
    这是「多维度校验」的核心数据源：调用方据 passed 判定每个维度是否达 100%。

    兼容旧结构（无 dimensions 字段）：退化为用聚合分合成一个「综合」项，
    保证历史结果/外部传入的 loop_result 仍能被正确判定。
    返回项：{"dim","label","score","threshold","passed"}。
    """
    items: List[Dict[str, Any]] = []
    for chk in (loop_result or {}).get("checks", []) or []:
        if chk.get("name") not in DELIVERABLE_PERFECT_CHECKS or chk.get("skipped"):
            continue
        dims = chk.get("dimensions") or {}
        if not dims:
            score = float(chk.get("score", 0.0) or 0.0)
            items.append({
                "dim": chk.get("name", ""),
                "label": chk.get("label") or chk.get("name") or "综合",
                "score": score,
                "threshold": LLM_SUPPLEMENT_DIM_THRESHOLD,
                "passed": score >= LLM_SUPPLEMENT_DIM_THRESHOLD,
            })
            continue
        for dim, info in dims.items():
            score = float(info.get("score", 0.0) or 0.0)
            threshold = float(
                info.get("threshold", LLM_SUPPLEMENT_DIM_THRESHOLD)
                or LLM_SUPPLEMENT_DIM_THRESHOLD
            )
            items.append({
                "dim": dim,
                "label": info.get("label") or dim,
                "score": score,
                "threshold": threshold,
                "passed": score >= threshold,
            })
    return items


def llm_supplement_dim_gaps(
    loop_result: Optional[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """返回「LLM补充」中未达通过线（默认 100%）的子维度明细。"""
    return [d for d in llm_supplement_dim_status(loop_result) if not d["passed"]]


def llm_supplement_dim_status_text(loop_result: Optional[Dict[str, Any]]) -> str:
    """把「LLM补充」各子维度的校验结果渲染成简短状态串。

    形如「专业性 100%✓，事实真实性 80%✗」，用于每轮验证日志。
    """
    parts = []
    for d in llm_supplement_dim_status(loop_result):
        mark = "✓" if d["passed"] else "✗"
        parts.append(f"{d['label']} {d['score']:.0f}%{mark}")
    return "，".join(parts)


def perfect_check_status_text(loop_result: Optional[Dict[str, Any]]) -> str:
    """把「要求满分」维度的当前得分渲染成简短状态串，如「LLM补充 84%」。"""
    parts = []
    for chk in (loop_result or {}).get("checks", []) or []:
        name = chk.get("name", "")
        if name in DELIVERABLE_PERFECT_CHECKS and not chk.get("skipped"):
            label = chk.get("label") or name
            parts.append(f"{label} {float(chk.get('score', 0.0) or 0.0):.0f}%")
    return "，".join(parts)


# ============================================================
# 交付物生成阶段定义
#
# 顺序说明：样本量计算必须在研究方案之前执行，
# 因为研究方案的「样本量和效能计算」章节需引用样本量结果，
# 保证两份交付物中的样本量数字一致。
# ============================================================
DELIVERABLE_STAGES = [
    {
        "stage": "文献检索",
        "module": "literature_search",
        "message": "帮我检索关于{项目名称}的相关文献",
        "required": True,
    },
    {
        "stage": "样本量计算",
        "module": "sample_size",
        "message": (
            "帮我计算{项目名称}的样本量，"
            "按两组率比较（试验组与对照组）估算，α=0.05，把握度=0.8，失访率=0.15"
        ),
        "required": True,
    },
    {
        "stage": "研究方案",
        "module": "protocol_generation",
        "message": "帮我生成{项目名称}的研究方案",
        "required": True,
    },
    {
        # 第 4 步按研究类型分流：
        #   干预性研究与前瞻性 RWE -> eCRF 设计（需前瞻采集数据）
        #   回顾性 RWE            -> 数据源适用性评估
        # 回顾性真实世界研究的数据来自 HIS/医保/登记库等既有数据源，
        # 不存在研究者按 CRF 前瞻录入的环节，故不做 eCRF；
        # 依 CDE 指导原则，此时应先评估数据源的相关性与可靠性。
        "stage": "eCRF设计",
        "module": "ecrf_design",
        "message": "帮我设计{项目名称}的eCRF表单",
        "required": True,
        "dynamic": "data_collection",
    },
    {
        # 第 5 步按研究类型分流：
        #   RCT 等干预性研究 -> 数据管理计划（DMP）
        #   RWE 真实世界研究 -> 数据治理计划（DGP）
        # 实际的 stage 名称与 message 在运行时依据项目的研究类型确定，
        # 详见 resolve_stages()。
        "stage": "数据管理计划",
        "module": "data_plan",
        "message": "帮我生成{项目名称}的数据管理计划",
        "required": True,
        "dynamic": "data_plan",
    },
    {
        "stage": "SAP统计计划",
        "module": "sap_generation",
        "message": "帮我生成{项目名称}的统计分析计划SAP",
        "required": True,
    },
    {
        # 第 7 步按研究类型分流：
        #   干预性研究 -> CSR（结构依 ICH E3）
        #   RWE       -> 真实世界研究报告（发表层面遵循 STROBE/RECORD-PE）
        "stage": "CSR研究报告",
        "module": "csr_generation",
        "message": "帮我生成{项目名称}的临床研究报告CSR",
        "required": False,
        "dynamic": "study_report",
    },
    {
        # 第 8 步：课题标书。
        # 排在方案／样本量／SAP 之后，标书的人群、分组、终点、随访、
        # 计划例数与统计方法均须与前序交付物同源，不得另起一套口径。
        # 此前流水线没有标书阶段，proposal_writing 模块无从被自动触发，
        # 其基线接入缺陷也长期无人发现。
        "stage": "课题标书",
        "module": "proposal_writing",
        "message": "帮我撰写{项目名称}的课题标书",
        "required": False,
    },
]


def resolve_stages(study_type: str) -> List[Dict[str, Any]]:
    """
    依据研究类型解析出本次实际执行的阶段列表。

    三处按研究类型分流：
      第 4 步：干预性/前瞻性 RWE 做 eCRF 设计；
               回顾性 RWE 做数据源适用性评估（其数据来自既有数据源，
               不存在按 CRF 前瞻录入的环节）；
      第 5 步：RCT 做数据管理计划，RWE 做数据治理计划；
      第 7 步：干预性研究出 CSR（ICH E3），RWE 出真实世界研究报告。

    :param study_type: 项目的研究类型（如 RCT / RWE / 回顾性队列研究）
    :return: 已解析的阶段定义列表
    """
    from backend.modules.data_plan.service import is_rwe, is_retrospective_rwe

    rwe = is_rwe(study_type)
    retro = is_retrospective_rwe(study_type)
    out: List[Dict[str, Any]] = []
    for st in DELIVERABLE_STAGES:
        dyn = st.get("dynamic")
        if dyn == "data_collection":
            if retro:
                out.append({
                    **st,
                    "stage": "数据源适用性评估",
                    "module": "data_suitability",
                    "message": "帮我生成{项目名称}的数据源适用性评估",
                })
            else:
                out.append(dict(st))
        elif dyn == "data_plan":
            name = "数据治理计划" if rwe else "数据管理计划"
            out.append({
                **st,
                "stage": name,
                "message": "帮我生成{项目名称}的" + name,
            })
        elif dyn == "study_report":
            if rwe:
                out.append({
                    **st,
                    "stage": "真实世界研究报告",
                    "message": "帮我生成{项目名称}的真实世界研究报告",
                })
            else:
                out.append(dict(st))
        else:
            out.append(dict(st))
    return out


# ============================================================
# 自动完成流程的默认截断点
#
# 需求：「科研项目自动完成流程 —— RCT 到 SAP 统计分析计划为止；
#        RWE 到 SAP 统计分析计划为止」。
#
# 取 module 名而非阶段名作为标识：第 4/5/7 步的阶段名随研究类型变化
# （见 resolve_stages），module 名才在两条路径上恒定，
# 因此一个 sap_generation 即同时覆盖 RCT 与 RWE。
#
# 被截掉的两步及其理由：
#   CSR 研究报告 / 真实世界研究报告 —— 需真实入组数据与统计结果支撑
#                （见 _csr_data_gate 的数据闸），无数据时产出的是空壳；
#   课题标书 —— 属基金申报环节，不是研究实施流程的交付物。
# 两者仍可在数据齐备后单独触发生成。
# ============================================================
DEFAULT_STOP_AFTER_MODULE = "sap_generation"


def stages_until(
    stages: List[Dict[str, Any]],
    stop_after_module: Optional[str],
) -> Tuple[List[Dict[str, Any]], bool]:
    """
    把阶段列表截断到指定 module 为止（含该 module 本身）。

    抽成公共函数是为了让「实际执行的阶段清单」与「展示给用户的阶段清单」
    共用同一套截断规则——两处各写一遍必然漂移，会出现
    「文案说要生成 8 个阶段、实际只跑 6 个」的数字不一致。

    :param stages: resolve_stages 的输出
    :param stop_after_module: 截断点 module 名；为空则不截断
    :return: (截断后的阶段列表, 截断是否生效)。
             module 不在列表中时返回 (原列表, False)，由调用方决定如何留痕，
             本函数不静默吞掉——拼错截断点会让整条流水线被全量执行。
    """
    if not stop_after_module:
        return list(stages), False
    mods = [s["module"] for s in stages]
    if stop_after_module not in mods:
        return list(stages), False
    cut = mods.index(stop_after_module)
    return list(stages[: cut + 1]), True


class ProjectAutoComplete:
    """
    科研项目自动完成服务
    根据项目信息自动生成全流程交付物，并对每个交付物执行 Loop 质量检查。

    工作流程：
    1. 获取项目信息（名称、专科、研究类型、描述）
    2. 确定研究设计基线（主要终点、人群、分组、统计方法），
       作为后续所有交付物项目相关内容的唯一来源
    3. 按顺序生成各阶段交付物，三处按研究类型分流：

       干预性研究（RCT/单臂等）：
         文献检索 → 样本量计算 → 研究方案 → eCRF设计
         → 数据管理计划 → SAP统计计划 → CSR研究报告

       回顾性真实世界研究：
         文献检索 → 样本量计算 → 研究方案 → 数据源适用性评估
         → 数据治理计划 → SAP统计计划 → 真实世界研究报告

       （前瞻性 RWE 第 4 步仍为 eCRF 设计，因其需前瞻采集数据）

    4. 每个阶段的关键结果传递给下游阶段，形成串联的上下文链
    5. 对每个交付物执行 LoopChecker 质量检查
    6. 检查未通过的交付物标记为"需重新生成"
    7. 返回总体完成报告

    使用示例：
        engine = HookLoopEngine()
        auto = ProjectAutoComplete(engine=engine)
        result = await auto.auto_complete("1")
    """

    def __init__(
        self,
        engine: Optional[HookLoopEngine] = None,
        loop_checker: Optional[LoopChecker] = None,
        user_id: Optional[int] = None,
    ):
        """
        :param engine: HookLoopEngine 实例（可选），为空时自动创建
        :param loop_checker: LoopChecker 实例（可选），为空时自动创建并关联 engine 的 LLM
        :param user_id: 当前用户 id，用于解析该用户自己的大模型配置（隔离）
        """
        if engine is not None:
            self.engine = engine
        else:
            self.engine = HookLoopEngine(user_id=user_id)

        if loop_checker is not None:
            self.loop_checker = loop_checker
        else:
            # 使用 engine 中的 LLM 服务创建 LoopChecker
            self.loop_checker = LoopChecker(
                llm_service=self.engine.llm_service
            )

    # ============================================================
    # 主方法：自动完成科研项目
    # ============================================================
    async def auto_complete(
        self,
        project_id: str,
        stages: Optional[List[str]] = None,
        progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
        stop_after_module: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        自动完成科研项目

        :param project_id: 项目 ID
        :param stages: 指定阶段名称列表（为空则全部执行）。
                       可选值：文献检索、研究方案、样本量计算、eCRF设计、
                       课题标书、SAP统计计划、CSR研究报告
        :param stop_after_module: 截断模式——执行到该 module 为止，其后的阶段
                       全部标记为 skipped。典型用法 "sap_generation"：
                       RCT/RWE 均跑到 SAP 统计分析计划为止，不生成 CSR 与标书
                       （CSR 需真实数据支撑，见 _csr_data_gate；标书属申报环节）。
                       取值为 module 名而非阶段名，因第 4/5/7 步的阶段名随研究
                       类型变化（见 resolve_stages），module 名才是稳定标识。
        :return: {
            "project_id": str,
            "project_name": str,
            "total_stages": int,
            "completed_stages": int,
            "failed_stages": int,
            "stages_detail": [
                {
                    "stage": str,
                    "module": str,
                    "status": "completed" | "failed" | "skipped",
                    "content_length": int,
                    "loop_check": {...},  # LoopChecker 返回的检查结果
                    "preview": str,       # 内容预览（前200字）
                }
            ],
            "overall_score": float,
            "summary": str,
        }
        """
        #region debug-point medag-service-stuck-stall: GLOBAL WALL-CLOCK TIMEOUT + CIRCUIT-BREAKER CONSTANTS
        import asyncio as _ac_aio
        # 整流程墙钟上限 60 min = 3600 s，超过一律中止，避免 LLM 掉线后 24h+ ghost task。
        AUTOCOMPLETE_TOTAL_WALL_TIMEOUT_S = 60 * 60
        # 单阶段补充轮次上限（Hard upper bound，见 DELIVERABLE_IMPROVE_MAX_ROUNDS）。
        AUTOCOMPLETE_STAGE_RETRY_MAX = DELIVERABLE_IMPROVE_MAX_ROUNDS
        # 预留收尾余量：补充闭环在剩余时间不足一轮时主动让路，
        # 避免把整流程拖到外层 wait_for 超时、丢弃全部已完成阶段。
        AUTOCOMPLETE_IMPROVE_MIN_TAIL_S = 240
        _deadline = (
            time.monotonic()
            + AUTOCOMPLETE_TOTAL_WALL_TIMEOUT_S
            - AUTOCOMPLETE_IMPROVE_MIN_TAIL_S
        )
        #endregion
        async with _ac_mw_ctx("autocomplete-run", subpath=project_id) as _outer:
            _outer.extra["stages"] = stages
            _outer.extra["stop_after_module"] = stop_after_module
            _outer.extra["total_wall_timeout_s"] = AUTOCOMPLETE_TOTAL_WALL_TIMEOUT_S
            _outer.extra["stage_retry_max"] = AUTOCOMPLETE_STAGE_RETRY_MAX
            _outer.extra["target_score"] = DELIVERABLE_TARGET_SCORE
            try:
                return await _ac_aio.wait_for(
                    self._auto_complete_body(
                        project_id=project_id,
                        stages=stages,
                        progress_callback=progress_callback,
                        stop_after_module=stop_after_module,
                        _outer=_outer,
                        _retry_ceiling=AUTOCOMPLETE_STAGE_RETRY_MAX,
                        _deadline=_deadline,
                    ),
                    timeout=AUTOCOMPLETE_TOTAL_WALL_TIMEOUT_S,
                )
            except _ac_aio.TimeoutError:
                logger.error(
                    "自动完成项目（id=%s）触发全局墙钟超时（%ds）已中止",
                    project_id, AUTOCOMPLETE_TOTAL_WALL_TIMEOUT_S,
                )
                _outer.extra["timed_out"] = True
                # wait_for 超时会取消 body 协程、丢弃其局部变量；但 body 每完成
                # 一个阶段就把快照写入 _outer.extra（在协程之外），故此处回收已
                # 完成阶段明细，避免一次超时把此前已生成并落盘的全部交付物一并丢弃。
                _partial = list(_outer.extra.get("partial_stages_detail") or [])
                _completed = int(_outer.extra.get("partial_completed", 0) or 0)
                _failed = int(_outer.extra.get("partial_failed", 0) or 0)
                _skipped = int(_outer.extra.get("partial_skipped", 0) or 0)
                _scored = int(_outer.extra.get("partial_scored_count", 0) or 0)
                _score_sum = float(
                    _outer.extra.get("partial_total_score_sum", 0.0) or 0.0
                )
                _overall = round(_score_sum / _scored, 2) if _scored > 0 else 0.0
                _proj = self._get_project_info(project_id)
                return {
                    "project_id": project_id,
                    "project_name": _proj.get("name", "") if _proj else "",
                    # 超时属「部分完成」：total_stages 记为已处理的阶段数
                    "total_stages": len(_partial),
                    "completed_stages": _completed,
                    "failed_stages": _failed,
                    "skipped_stages": _skipped,
                    "stages_detail": _partial,
                    "overall_score": _overall,
                    "timed_out": True,
                    "summary": (
                        f"自动完成全局超时（{AUTOCOMPLETE_TOTAL_WALL_TIMEOUT_S//60} 分钟）："
                        f"已完成 {_completed}/{len(_partial)} 个阶段（其余因超时中止），"
                        "请稍后重试或联系管理员。"
                    ),
                }

    async def _auto_complete_body(
        self,
        project_id: str,
        stages: Optional[List[str]],
        progress_callback: Optional[Callable[[Dict[str, Any]], None]],
        stop_after_module: Optional[str],
        _outer,
        _retry_ceiling: int = 1,
        _deadline: Optional[float] = None,
    ) -> Dict[str, Any]:
        # ---- 1. 获取项目信息 ----
        project_info = self._get_project_info(project_id)
        if project_info is None:
            return {
                "project_id": project_id,
                "project_name": "",
                "total_stages": 0,
                "completed_stages": 0,
                "failed_stages": 0,
                "stages_detail": [],
                "overall_score": 0.0,
                "summary": f"项目 ID「{project_id}」不存在，无法执行自动完成。",
            }

        project_name = project_info.get("name", "")
        project_context = self._build_project_context(project_info)

        # ---- 2. 确定要执行的阶段 ----
        # 第 4/5/7 步按研究类型分流（详见 resolve_stages），
        # 故此处先依据项目的研究类型解析出本次实际的阶段列表，
        # 再把调用方指定的阶段名归一到这些实际名称上——
        # 否则续跑「CSR研究报告」在 RWE 项目里会因名称不符而被跳过。
        active_stages = resolve_stages(project_info.get("study_type", ""))
        active_stage_names = [s["stage"] for s in active_stages]
        target_stages = self._filter_stages(stages, active_stages)

        # ---- 2.1 截断模式：执行到指定 module 为止 ----
        # 需求「科研项目自动完成流程跑到 SAP 统计分析计划为止」的落点。
        # 这里只收窄 target_stages（把截断点之后的阶段移出执行清单），
        # 不改动 active_stages——因为下面的主循环仍要遍历全部阶段，
        # 把被截掉的阶段如实记为 skipped 并计入 stages_detail，
        # 前端才能显示「后续阶段未执行」而不是凭空少了几行。
        if stop_after_module:
            kept_stages, applied = stages_until(active_stages, stop_after_module)
            if not applied:
                # 不静默：截断点拼错会导致整条流水线被全量执行，必须留痕
                logger.warning(
                    "stop_after_module=「%s」在当前研究类型的流程中不存在，"
                    "本次不做截断。可选 module：%s",
                    stop_after_module, [s["module"] for s in active_stages],
                )
            else:
                kept = [s["stage"] for s in kept_stages]
                if target_stages is None:
                    target_stages = kept
                else:
                    # 与调用方显式指定的阶段取交集，两个条件都要满足
                    target_stages = [s for s in target_stages if s in kept]
                logger.info(
                    "截断模式生效：执行到 module=%s 为止，本次计划阶段=%s",
                    stop_after_module, target_stages,
                )

        # 进度回调辅助函数
        # 研究设计基线是 7 个交付物阶段之前的准备步骤，
        # 用可变标记记录其状态并随进度下发，供前端单独呈现。
        _prep_state = {"baseline_ready": False}

        def _report_progress(
            current_stage: str,
            current_status: str,
            completed_stages: List[Dict[str, Any]],
            total: int,
            message: str = "",
        ):
            """向外部回调报告当前进度"""
            if progress_callback is None:
                return
            done_count = sum(1 for s in completed_stages if s.get("status") in ("completed", "failed"))
            percent = round((done_count / total * 100), 1) if total > 0 else 0.0
            progress_callback({
                "status": "running",
                "current_stage": current_stage,
                "current_status": current_status,  # generating / checking / completed / failed
                "completed_stages": list(completed_stages),
                "progress_percent": percent,
                "total_stages": total,
                "done_stages": done_count,
                # 下发本次实际执行的阶段顺序，供前端按真实顺序渲染进度卡，
                # 避免前端硬编码顺序与后端不一致。
                # 口径同 total_target：交集为空时本次确实一个阶段都不执行，
                # 按 truthy 回退成全量清单会让前端画出 8 行「等待中」，
                # 而 total 却是 0，两者自相矛盾。
                "all_stages": (
                    list(target_stages) if target_stages is not None
                    else list(active_stage_names)
                ),
                # 设计基线是否已确定（前端据此把它显示为已完成的准备步骤）
                "baseline_ready": _prep_state["baseline_ready"],
                # 项目 id：CSR 等待上传数据时，前端据此把上传请求
                # 指向正确的项目
                "project_id": str(project_id),
                "message": message,
            })

        # 口径与下面主循环的 `if target_stages is not None` 保持一致：
        # 截断模式与调用方指定阶段取交集后可能得到空列表，此时
        # 「计划执行 0 个阶段、全部 skipped」才是真相；若按 truthy 判断
        # 会回退成 len(active_stages)，报出 total=8/completed=0 的矛盾数字。
        total_target = (
            len(target_stages) if target_stages is not None
            else len(active_stages)
        )
        _report_progress("初始化", "starting", [], total_target, "正在初始化自动完成流程...")

        # ---- 2.5 建立研究设计基线 ----
        # 在任何交付物生成之前先确定主要终点、终点类型、人群、分组、随访、
        # 统计方法等核心要素，作为七份交付物共同遵循的「单一事实来源」。
        # 这同时打破了「样本量需要终点类型 / 方案需要样本量」的循环依赖：
        # 终点类型由基线确定 -> 样本量据此选对统计模型 -> 方案再引用样本量结果。
        from backend.modules.study_baseline import (
            build_baseline, enrich_from_protocol,
        )

        _report_progress(
            "研究设计基线", "generating", [], total_target,
            "正在确定研究设计基线（主要终点、人群、分组、统计方法）...",
        )
        try:
            # 基线是全部交付物的口径来源（终点、分组、统计模型），
            # 一旦超时回退到通用模板，下游七份交付物都会偏离真实设计，
            # 且 CSR 会因终点为占位文本而无法定位数据列。
            # 故给足时限，宁可多等也不要退化。
            # budget 比闸门短 10s：LLM 层据此切分「主模型窗口 + 故障转移预留」，
            # 保证在被 wait_for 硬砍前有机会切到备选模型。
            baseline = await asyncio.wait_for(
                build_baseline(
                    project_info, self.engine.llm_service, budget=410.0
                ),
                timeout=420,
            )
        except Exception as exc:
            logger.warning(
                "建立设计基线超时/异常，回退到通用模板（下游交付物可能"
                "偏离真实设计，建议重跑）: %s", exc,
            )
            baseline = await build_baseline(project_info, None)

        # 基线已确定，供前端把该准备步骤标记为完成
        _prep_state["baseline_ready"] = True

        logger.info(
            "设计基线：终点=%s | 类型=%s | 模型=%s",
            baseline.primary_endpoint[:50],
            baseline.primary_endpoint_type,
            baseline.design_type,
        )

        # ---- 3. 逐阶段生成交付物 ----
        stages_detail: List[Dict[str, Any]] = []
        completed_count = 0
        failed_count = 0
        skipped_count = 0
        total_score_sum = 0.0
        scored_count = 0
        # 跨阶段结果累积：保证后续交付物引用前序阶段已确定的数据
        prior_results: Dict[str, Any] = {}
        # 各阶段完整正文，供流程末尾做跨文档一致性校验
        # （stages_detail 中仅保留 200 字预览，不足以比对）
        stage_contents: Dict[str, str] = {}

        def _publish_partial() -> None:
            """把当前进度快照写入外层上下文（``_outer.extra``）。

            外层 ``auto_complete`` 用 ``asyncio.wait_for`` 包裹本协程，墙钟
            超时会取消本协程、丢弃全部局部变量；但 ``_outer.extra`` 在协程
            之外创建，故每完成一个阶段就同步快照，超时分支即可回收已完成
            阶段明细，避免一次超时把此前已生成并落盘的全部交付物一并丢弃。
            """
            try:
                _outer.extra["partial_stages_detail"] = list(stages_detail)
                _outer.extra["partial_completed"] = completed_count
                _outer.extra["partial_failed"] = failed_count
                _outer.extra["partial_skipped"] = skipped_count
                _outer.extra["partial_total_score_sum"] = total_score_sum
                _outer.extra["partial_scored_count"] = scored_count
            except Exception:
                pass

        for stage_info in active_stages:
            stage_name = stage_info["stage"]
            module = stage_info["module"]
            message_template = stage_info["message"]
            required = stage_info["required"]

            # 如果指定了阶段过滤器，且当前阶段不在列表中，则跳过
            if target_stages is not None and stage_name not in target_stages:
                stages_detail.append({
                    "stage": stage_name,
                    "module": module,
                    "status": "skipped",
                    "content_length": 0,
                    "loop_check": None,
                    "preview": "",
                })
                skipped_count += 1
                continue

            # ---- 生成阶段消息 ----
            # 样本量阶段的统计模型与效应假设改由基线推导，
            # 不再使用硬编码的「两组率比较」，避免与方案主要终点类型错配。
            if module == "sample_size":
                message = baseline.sample_size_message()
            else:
                message = message_template.replace("{项目名称}", project_name)

            # 将设计基线注入本阶段上下文（含针对该交付物的专项约束）
            stage_context = project_context + "\n\n" + baseline.to_context(module)

            # ---- CSR 数据门控 ----
            # CSR 必须建立在真实数据与统计分析结果之上。若无上传数据，
            # 继续生成只会产出满是【需提供】占位符的空壳报告，
            # 故此处暂停并给出上传指引与数据模板。
            if module == "csr_generation":
                gate = await self._csr_data_gate(
                    project_name=project_name,
                    project_id=project_id,
                    baseline=baseline,
                    prior_results=prior_results,
                    stage_contents=stage_contents,
                )
                if not gate["ready"]:
                    _report_progress(
                        stage_name, "awaiting_data", stages_detail, total_target,
                        "CSR 需要研究数据，已暂停等待上传",
                    )
                    stage_contents[stage_name] = gate["content"]
                    stages_detail.append({
                        "stage": stage_name,
                        "module": module,
                        "status": "awaiting_data",
                        "content_length": len(gate["content"]),
                        "loop_check": None,
                        "preview": gate["content"][:200],
                    })
                    skipped_count += 1
                    # 落盘上传指引，便于用户查看所需数据格式
                    try:
                        save_deliverable(
                            project_name=project_name,
                            project_id=project_id,
                            stage_name=stage_name,
                            module=module,
                            content=gate["content"],
                            also_docx=False,
                        )
                    except Exception:
                        pass
                    logger.info("CSR 阶段暂停：等待上传研究数据")
                    continue
                # 数据就绪：把统计分析结果并入上下文与前序结果
                prior_results["统计分析结果"] = gate["stats_markdown"]
                stage_context += "\n\n" + gate["stats_context"]

            # 报告：开始生成此阶段
            _report_progress(
                stage_name, "generating", stages_detail, total_target,
                f"正在生成「{stage_name}」...",
            )

            # ---- 执行生成 ----
            _stage_started_at = time.monotonic()
            try:
                content, loop_result = await self._generate_and_check(
                    message=message,
                    module=module,
                    project_context=stage_context,
                    prior_results=prior_results,
                )

                if content and content.strip():
                    # 本阶段首次生成的真实耗时，用于估算单轮补充的开销
                    _first_round_elapsed = max(
                        0.0, time.monotonic() - _stage_started_at
                    )

                    # ---- 目标分驱动的自动补充闭环 ----
                    # LoopChecker 的首次检查只回答「是否通过」（总分 ≥ PASS_THRESHOLD）。
                    # 需求要求交付物持续补充到「优秀」：只要综合评分低于目标分、
                    # 或「要求满分」的维度（如 LLM补充）任一子维度未达 100%，且 LLM 可用，
                    # 就依据质检的 issues/suggestions 继续重新生成/补充，
                    # 并始终保留历次最优结果，直到全部维度达标或耗尽补充轮次上限。
                    # 「是否通过」仍以 overall_passed 为准，目标分不改变既有通过口径。
                    _best_score = (
                        float(loop_result.get("total_score", 0) or 0)
                        if loop_result else 0.0
                    )
                    _best_unmet = unmet_target_count(loop_result, _best_score)
                    if (_retry_ceiling > 0
                            and _best_unmet > 0
                            and self.engine.llm_service.is_available()):
                        # 用首次生成的真实耗时估算单轮补充开销（下限 30s）；
                        # 剩余时间不足以完成一轮时不再开始，避免把整流程拖入全局墙钟超时。
                        _round_cost = max(30.0, _first_round_elapsed * 1.2)
                        logger.info(
                            "阶段「%s」首次校验未通过（综合 %.1f/目标 %.0f 分，"
                            "待达标 %d 项；LLM补充维度：%s），开始循环补充验证（上限 %d 轮）",
                            stage_name, _best_score, DELIVERABLE_TARGET_SCORE, _best_unmet,
                            llm_supplement_dim_status_text(loop_result)
                            or perfect_check_status_text(loop_result) or "无",
                            _retry_ceiling,
                        )
                        _rounds_done = 0
                        while (_rounds_done < _retry_ceiling and _best_unmet > 0):
                            if _deadline is not None:
                                _time_left = _deadline - time.monotonic()
                                if _time_left < _round_cost:
                                    logger.info(
                                        "阶段「%s」剩余 %.0fs 不足以完成一轮补充（约需 %.0fs），停止补充",
                                        stage_name, _time_left, _round_cost,
                                    )
                                    break
                            _rounds_done += 1
                            _perfect_txt = perfect_check_status_text(loop_result)
                            _report_progress(
                                stage_name, "generating", stages_detail, total_target,
                                f"「{stage_name}」正在补充（第 {_rounds_done}/{_retry_ceiling} 轮，"
                                f"综合 {_best_score:.1f} 分/目标 {DELIVERABLE_TARGET_SCORE:.0f} 分"
                                + (f"，{_perfect_txt}" if _perfect_txt else "")
                                + "）...",
                            )
                            retry_content, retry_result = await self._generate_and_check(
                                message=self._build_retry_message(message, loop_result),
                                module=module,
                                project_context=stage_context,
                                prior_results=prior_results,
                            )
                            if not (retry_content and retry_content.strip() and retry_result):
                                logger.warning(
                                    "阶段「%s」第 %d/%d 轮补充未产出有效内容，继续重试",
                                    stage_name, _rounds_done, _retry_ceiling,
                                )
                                continue
                            retry_score = float(retry_result.get("total_score", 0) or 0)
                            retry_unmet = unmet_target_count(retry_result, retry_score)
                            # 逐维度记录本轮校验结果（含 LLM补充 各子维度的通过状态）
                            logger.info(
                                "阶段「%s」第 %d/%d 轮补充验证结果：综合 %.1f 分，"
                                "待达标 %d 项；LLM补充维度：%s",
                                stage_name, _rounds_done, _retry_ceiling,
                                retry_score, retry_unmet,
                                llm_supplement_dim_status_text(retry_result)
                                or perfect_check_status_text(retry_result) or "无",
                            )
                            # 采用历次最优：先比「未达标项」多少（越少越好），相同时再比综合分。
                            # 否则会被综合分略降但 LLM补充 已达 100% 的更优结果误拒。
                            if (retry_unmet, -retry_score) <= (_best_unmet, -_best_score):
                                content = retry_content
                                loop_result = retry_result
                                _best_score = retry_score
                                _best_unmet = retry_unmet
                        if _rounds_done > 0 and loop_result is not None:
                            # 记录补充轨迹与逐维度校验结果，便于回看「补了几轮、各维度是否达标」
                            loop_result["improve_rounds"] = _rounds_done
                            loop_result["target_score"] = DELIVERABLE_TARGET_SCORE
                            loop_result["perfect_check_scores"] = perfect_check_scores(
                                loop_result
                            )
                            loop_result["llm_supplement_dimensions"] = (
                                llm_supplement_dim_status(loop_result)
                            )
                            loop_result["target_reached"] = _best_unmet == 0
                            if _best_unmet == 0:
                                logger.info(
                                    "阶段「%s」循环补充验证通过：全部维度达 100%%，共补充 %d 轮",
                                    stage_name, _rounds_done,
                                )
                            else:
                                logger.warning(
                                    "阶段「%s」循环补充验证未完全通过：已补满 %d 轮，"
                                    "仍有 %d 项未达 100%%（%s），保留历次最优结果",
                                    stage_name, _rounds_done, _best_unmet,
                                    llm_supplement_dim_status_text(loop_result) or "无",
                                )

                    # ---- 判定状态（以最终采纳的结果为准）----
                    status = "completed" if (
                        loop_result and loop_result.get("overall_passed", False)
                    ) else "failed"

                    if status == "completed":
                        completed_count += 1
                    else:
                        failed_count += 1

                    # 累加分数（用于计算总体得分）
                    if loop_result:
                        total_score_sum += loop_result.get("total_score", 0)
                        scored_count += 1

                    preview = content[:200] if content else ""
                    content_length = len(content) if content else 0

                    # ---- 累积关键结果，供后续阶段引用（保证数据一致）----
                    # 每个阶段都要把自己的关键产出交给下游，形成串联的上下文链，
                    # 否则各交付物只能各自依据基线独立生成，彼此缺乏呼应。
                    if module == "literature_search":
                        # 文献检索的结论是方案「研究背景」与标书立项依据的来源
                        prior_results["文献检索结论"] = (
                            self._extract_literature_essentials(content)
                        )
                    elif module == "sample_size":
                        ss_summary = self._extract_sample_size_summary(content)
                        if ss_summary:
                            # 只传数字结论本体，不再拼接面向 LLM 的元指令。
                            # 该串会被 protocol/SAP/CSR 直接内联进交付物正文，
                            # 拼进来的「注意：…必须与以上数字完全一致」会作为
                            # 噪声出现在成稿里；而三个下游模块的提示词构建
                            # （_build_chapter_prompt 等）都已各自附带同义约束语，
                            # 此处拼接纯属重复。
                            prior_results["样本量计算结果"] = ss_summary
                        # 回填到基线，使后续所有阶段都拿到同一组数字
                        self._fill_sample_size_into_baseline(baseline, content)
                    elif module == "protocol_generation":
                        # 方案落定后，抽取结构化要素供下游引用。
                        # 此前直接截断前 1500 字，终点定义等关键内容常被截掉，
                        # 改为按章节定向抽取。
                        prior_results["研究方案要点"] = (
                            self._extract_protocol_essentials(content)
                        )
                        baseline = enrich_from_protocol(baseline, content)
                    elif module == "ecrf_design":
                        # eCRF 的字段清单决定了 SAP 的可分析变量与
                        # CSR 的数据来源，也是数据上传模板的依据
                        prior_results["eCRF采集字段"] = (
                            self._extract_ecrf_essentials(content)
                        )
                    elif module == "data_suitability":
                        # 适用性评估的结论约束数据治理计划的治理重点，
                        # 其识别出的偏倚与缺失机制也是 SAP 敏感性分析的依据
                        prior_results["数据源适用性结论"] = (
                            self._extract_suitability_essentials(content)
                        )
                    elif module == "data_plan":
                        prior_results["数据管理要点"] = (
                            self._extract_data_plan_essentials(content)
                        )
                    elif module == "sap_generation":
                        prior_results["统计分析计划要点"] = (
                            self._extract_sap_essentials(content)
                        )

                    # ---- 保存交付物到文件 ----
                    file_path = save_deliverable(
                        project_name=project_name,
                        stage_name=stage_name,
                        module=module,
                        content=content,
                        loop_check=loop_result,
                        project_id=project_id,
                    )
                else:
                    status = "failed"
                    failed_count += 1
                    preview = ""
                    content_length = 0
                    loop_result = loop_result or {
                        "overall_passed": False,
                        "total_score": 0.0,
                        "summary": "生成内容为空",
                        "regenerate_needed": True,
                    }

                # 保留完整正文用于末尾的跨文档一致性校验
                if content:
                    stage_contents[stage_name] = content

                stages_detail.append({
                    "stage": stage_name,
                    "module": module,
                    "status": status,
                    "content_length": content_length,
                    "loop_check": loop_result,
                    "preview": preview,
                    "file_path": file_path if status in ("completed", "failed") and content and content.strip() else None,
                })
                # 阶段结果已入账，同步快照供超时分支回收
                _publish_partial()

                # 报告：此阶段已完成
                stage_status_label = "✅ 通过" if status == "completed" else "❌ 未通过"
                loop_score = loop_result.get("total_score", 0) if loop_result else 0
                _report_progress(
                    stage_name, status, stages_detail, total_target,
                    f"「{stage_name}」{stage_status_label}（质量评分: {loop_score:.1f}）",
                )

            except Exception as exc:
                logger.exception(
                    "阶段「%s」生成异常: %s", stage_name, exc
                )
                failed_count += 1
                stages_detail.append({
                    "stage": stage_name,
                    "module": module,
                    "status": "failed",
                    "content_length": 0,
                    "loop_check": {
                        "overall_passed": False,
                        "total_score": 0.0,
                        "summary": f"生成异常: {exc}",
                        "regenerate_needed": True,
                    },
                    "preview": "",
                })
                # 阶段失败结果已入账，同步快照供超时分支回收
                _publish_partial()

                # 报告：此阶段异常
                _report_progress(
                    stage_name, "failed", stages_detail, total_target,
                    f"「{stage_name}」生成异常: {exc}",
                )

        # ---- 报告：全部阶段完成 ----
        _report_progress(
            "完成", "done", stages_detail, total_target,
            f"全部 {total_target} 个阶段已处理完毕",
        )

        # ---- 4. 计算总体得分 ----
        # 所有已实际生成的阶段都必须计入分母，未通过/异常阶段按其实际得分
        # （通常为0）计入，避免"只统计成功阶段"导致总分虚高。
        #
        # 但以下两类阶段不参与计分，因为它们并未真正生成交付物：
        #   skipped       —— 前置条件不满足被跳过
        #   awaiting_data —— CSR 数据门控暂停，落盘的是上传指引而非报告，
        #                    其 loop_check 为 None。若计入则按 0 分处理，
        #                    会把一次正常暂停当作质量缺陷，
        #                    实测可使总体得分被低估近 19 分。
        NON_SCORING_STATUS = {"skipped", "awaiting_data"}
        score_sum = 0.0
        counted = 0
        for sd in stages_detail:
            if sd.get("status") in NON_SCORING_STATUS:
                continue
            lc = sd.get("loop_check") or {}
            score_sum += float(lc.get("total_score", 0.0) or 0.0)
            counted += 1

        base_overall = score_sum / counted if counted > 0 else 0.0

        # ---- 通过率折算：未通过的阶段应拉低总体得分 ----
        # 总体得分 = 各阶段均分 × (0.6 + 0.4 × 通过率)
        pass_rate = (completed_count / counted) if counted > 0 else 0.0
        overall_score = base_overall * (0.6 + 0.4 * pass_rate)

        # ---- 4.5 交付物一致性校验 ----
        # 逐阶段质检只看单份文档，无法发现「方案说 236 例、SAP 说 200 例」
        # 这类跨文档矛盾，故在此做横向比对。
        #
        # 顺序要求：本段必须在总体得分「定稿」之前执行。
        # 原实现先把 overall_score 夹取到最终值再做校验，校验结果只写进
        # 报告文本，对分数没有任何影响——即使检出「基线预设 Cox、CSR 正文
        # 写 t 检验」这种严重矛盾，总分仍与完全自洽的项目一模一样，
        # 使一致性校验退化为纯提示信息。
        consistency: Dict[str, Any] = {}
        try:
            from backend.modules.consistency_check import (
                check_consistency, format_consistency_report,
            )
            consistency = check_consistency(
                [
                    {
                        "stage": s["stage"],
                        "module": s["module"],
                        "status": s["status"],
                        "content": stage_contents.get(s["stage"], ""),
                    }
                    for s in stages_detail
                ],
                baseline=baseline,
            )
            if consistency.get("issues"):
                logger.warning(
                    "一致性校验发现 %d 处矛盾：%s",
                    len(consistency["issues"]),
                    consistency["issues"][:3],
                )
            else:
                logger.info("一致性校验通过（%s 分）", consistency.get("score"))
        except Exception as exc:
            logger.warning("一致性校验执行失败: %s", exc)
            consistency = {}

        # ---- 4.6 一致性折算：跨文档矛盾必须拉低总体得分 ----
        # 总体得分 = 阶段均分 × 通过率系数 × 一致性系数
        # 一致性系数 = 0.7 + 0.3 × (一致性得分 / 100)
        #   全部自洽（100 分）→ 系数 1.0，不扣分；
        #   矛盾密集（0 分）  → 系数 0.7，最多扣掉 30%。
        # 取 0.3 的权重是为了让矛盾「显著但不淹没」阶段质量本身：
        # 单处矛盾（一致性 88 分）约扣 3.6%，足以在报告中体现，
        # 又不至于让一处措辞差异把一份合格交付物判为不合格。
        # 校验因异常未执行时（consistency 为空）不做折算，避免
        # 校验模块自身故障反过来惩罚项目得分。
        consistency_factor = 1.0
        if consistency:
            try:
                _cs = float(consistency.get("score", 100.0) or 0.0)
                _cs = max(0.0, min(100.0, _cs))
                consistency_factor = 0.7 + 0.3 * (_cs / 100.0)
                overall_score = overall_score * consistency_factor
                if consistency.get("issues"):
                    logger.info(
                        "一致性折算：系数 %.4f（一致性 %.1f 分，%d 处矛盾）",
                        consistency_factor, _cs, len(consistency["issues"]),
                    )
            except (TypeError, ValueError) as exc:
                logger.warning("一致性折算跳过（得分字段异常）: %s", exc)
                consistency_factor = 1.0
            # 注意：只在校验确实执行过时写入该键。
            # 若对空 dict 也赋值，consistency 会变为非空，
            # 下游 `if consistency:` 会误判校验已执行并尝试渲染空报告。
            consistency["applied_factor"] = round(consistency_factor, 4)
        overall_score = max(0.0, min(100.0, overall_score))

        # ---- 5. 生成摘要 ----
        summary = self._build_summary(
            project_name=project_name,
            # 口径必须与主循环的 `if target_stages is not None` 及上面的
            # total_target 完全一致：交集为空时计划阶段数就是 0，
            # 按 truthy 回退成 len(active_stages) 会让摘要出现
            # 「共 8 个阶段 / 完成 0 / 跳过 8」这类自相矛盾的数字。
            total=(
                len(target_stages) if target_stages is not None
                else len(active_stages)
            ),
            completed=completed_count,
            failed=failed_count,
            skipped=skipped_count,
            overall_score=overall_score,
            stages_detail=stages_detail,
        )

        # 把一致性校验结论并入摘要，便于直接定位需返工的阶段
        if consistency:
            try:
                from backend.modules.consistency_check import (
                    format_consistency_report,
                )
                summary = summary + "\n\n" + format_consistency_report(consistency)
            except Exception:
                pass

        return {
            "project_id": project_id,
            "project_name": project_name,
            # 口径必须与进度期下发的 total_stages（= total_target）一致。
            # 原先用 len(stages_detail)：该列表把被截断/未点名的阶段也按
            # skipped 如实记录了进去，于是截断模式下前端会先看到
            # 「总阶段 6」（进度卡），任务结束后同一项目突然变成
            # 「总阶段 8 / 已完成 6」——总数在流程中途凭空变大，
            # 且与摘要里的 total 也对不上。被截阶段仍完整保留在
            # stages_detail 中供前端渲染「未执行」，只是不再计入总数。
            "total_stages": total_target,
            # 被截断或未点名的阶段数单列，供前端区分
            # 「计划内但失败」与「本次不在计划内」
            "skipped_stages": skipped_count,
            "completed_stages": completed_count,
            "failed_stages": failed_count,
            "stages_detail": stages_detail,
            "overall_score": round(overall_score, 2),
            "summary": summary,
            "output_dir": get_project_output_dir(project_name, project_id),
            "design_baseline": baseline.to_dict(),
            "consistency_check": consistency,
        }


    # ============================================================
    # 辅助方法：跨阶段结果传递
    # ============================================================
    # ============================================================
    # CSR 数据门控
    # ============================================================
    async def _csr_data_gate(
        self,
        project_name: str,
        project_id: Any,
        baseline: Any,
        prior_results: Dict[str, Any],
        stage_contents: Dict[str, str],
    ) -> Dict[str, Any]:
        """
        CSR 生成前的数据门控。

        有数据 -> 执行数据核查与统计分析，返回可写入 CSR 的结果；
        无数据 -> 生成上传指引与数据模板，返回 ready=False。

        :return: {"ready", "content", "stats_markdown", "stats_context"}
        """
        from backend.modules.study_data.service import (
            find_uploaded_data, audit_data, format_audit_report,
            build_data_template, write_data_template, project_data_dir,
        )

        bl = baseline.to_dict() if hasattr(baseline, "to_dict") else dict(baseline)

        # 从 eCRF 交付物中还原字段结构，用于校验数据与生成模板
        ecrf_fields = self._extract_ecrf_fields(
            stage_contents.get("eCRF设计", "")
        )

        data_file = find_uploaded_data(project_name, project_id)

        if not data_file:
            # 生成数据模板，降低用户准备数据的成本
            tpl_path = None
            try:
                cols, notes = build_data_template(ecrf_fields, bl)
                d = project_data_dir(project_name, project_id)
                tpl_path = write_data_template(
                    str(d / f"{project_name}_数据模板.xlsx"), cols, notes, bl,
                )
            except Exception as exc:
                logger.warning("生成数据模板失败: %s", exc)
                cols, notes = [], []

            return {
                "ready": False,
                "content": self._build_upload_guide(
                    project_name, bl, cols, notes, tpl_path,
                ),
                "stats_markdown": "",
                "stats_context": "",
            }

        # ---- 数据核查 ----
        rep = audit_data(data_file, ecrf_fields, bl)
        if rep.get("error") or not rep.get("ok"):
            guide = ["# CSR 研究报告：数据核查未通过", ""]
            guide.append(
                "已检测到上传的研究数据，但核查发现阻断性问题，"
                "暂不生成 CSR，以免报告基于错误数据。"
            )
            guide.append("")
            guide.append(format_audit_report(rep))
            guide.append("")
            guide.append("请修正后重新上传，然后输入「继续生成CSR」。")
            return {
                "ready": False,
                "content": "\n".join(guide),
                "stats_markdown": "",
                "stats_context": "",
            }

        # ---- 统计分析 ----
        from backend.modules.statistical_analysis.service import (
            StatisticalAnalysisService,
        )
        chart_dir = get_project_output_dir(project_name, project_id)
        stats = await StatisticalAnalysisService().run({
            "data_file": data_file,
            "baseline": bl,
            "output_dir": chart_dir,
            "sap_text": prior_results.get("统计分析计划要点", ""),
        })
        if stats.get("error"):
            guide = ["# CSR 研究报告：统计分析未完成", ""]
            guide.append(f"数据核查已通过，但统计分析失败：{stats['error']}")
            guide.append("")
            guide.append(format_audit_report(rep))
            return {
                "ready": False,
                "content": "\n".join(guide),
                "stats_markdown": "",
                "stats_context": "",
            }

        svc = StatisticalAnalysisService()
        # 必须传下载端点前缀：留空时 to_markdown 只输出
        # 「- 图注：`文件名`」的纯文本条目（service.py:1768），
        # 图表在 CSR 里既不显示也不被 DOCX 渲染器嵌入，
        # 等于统计图白做了。HTTP 端点走的是同一约定
        # （main.py:658 url_prefix），此处必须对齐。
        # project_id 可能为 None，此时无法构造合法下载 URL，
        # 只能退回纯文件名，不能拼出 /deliverables/None/ 的死链。
        img_prefix = (
            f"/api/v1/deliverables/{project_id}/download/"
            if project_id else ""
        )
        stats_md = svc.to_markdown(stats, img_prefix)
        # 供 LLM 引用的强约束上下文
        ctx = [
            "=== 统计分析结果（CSR 的所有数值必须原样引用，禁止另行编造）===",
            stats_md,
            "",
            "※ CSR 中的例数、率、均值、P 值、置信区间必须与以上结果完全一致；",
            "※ 结果章节须引用上述统计图表；",
            "※ 未在以上结果中出现的数值一律使用【需提供】占位符。",
        ]
        # 分析方法偏离与未纳入终点属 ICH E9 强制披露项，
        # 仅放进上下文不够——必须明确要求 LLM 写进 CSR 正文，
        # 否则模型会当成参考信息而略过，审核者看不到偏离。
        if stats.get("method_deviation"):
            ctx.append(
                "※ 以上「分析方法偏离说明」必须在 CSR 统计方法章节"
                "或方案偏离章节如实转述，不得省略、不得淡化；"
                "解释疗效结论时须一并说明其影响。"
            )
        if stats.get("skipped_endpoints"):
            ctx.append(
                "※ 以上「未纳入分析的次要终点」必须在 CSR 中列出并说明原因，"
                "不得当作未预设终点静默省略。"
            )
        # 记录核查报告，供报告摘要引用
        prior_results["数据核查结论"] = format_audit_report(rep)
        # P 值可能为 None（如 scipy 缺失导致检验未完成），
        # 直接用 %.4f 会抛 TypeError 丢掉整条日志，故先转成字符串
        _pv = (stats.get("primary") or {}).get("p_value")
        logger.info(
            "CSR 数据就绪：%d 例，主要终点 P=%s",
            stats.get("n_total", 0),
            "未得出" if _pv is None else f"{_pv:.4f}",
        )
        return {
            "ready": True,
            "content": "",
            "stats_markdown": stats_md,
            "stats_context": "\n".join(ctx),
        }

    # ------------------------------------------------------------------
    @staticmethod
    def _build_upload_guide(
        project_name: str, bl: Dict[str, Any],
        cols: List[str], notes: List[str], tpl_path: Optional[str],
    ) -> str:
        """生成「等待上传数据」的指引内容"""
        L = ["# CSR 研究报告：等待上传研究数据", ""]
        L.append(
            "CSR（临床研究报告）必须建立在真实研究数据与统计分析结果之上，"
            "因此本阶段暂停，等待上传数据。"
        )
        L.append("")
        L.append("## 为什么需要先上传数据")
        L.append("")
        L.append(
            "CSR 的核心是研究结果：分析集人数、各组终点数值、"
            "检验统计量、P 值、置信区间与统计图表。"
            "这些数值只能来自实际数据，无法预先撰写——"
            "若跳过数据直接生成，报告中的所有结果都只能是占位符。"
        )
        L.append("")
        L.append("## 上传后将自动完成")
        L.append("")
        L.append("1. **数据核查**：例数、分组人数、缺失值、异常值、重复编号")
        L.append("2. **统计分析**：依研究方案的主要终点类型自动选择检验方法")
        if bl.get("primary_endpoint_type"):
            method_map = {
                "binary": "卡方检验 / Fisher 精确检验（含率差、RR、OR 及 95%CI）",
                "continuous": "两独立样本 t 检验 / Mann-Whitney U（含均差及 95%CI）",
                "survival": "Log-rank 检验（含中位生存时间）",
                "count": "率比分析",
            }
            m = method_map.get(bl["primary_endpoint_type"], "")
            if m:
                L.append(f"   - 本研究主要终点为 "
                         f"{bl['primary_endpoint_type']} 类型，将采用：{m}")
        L.append("3. **统计图表**：主要终点比较图与效应量森林图")
        L.append("4. **生成 CSR**：结果章节引用上述统计数值与图表")
        L.append("")

        L.append("## 数据格式要求")
        L.append("")
        L.append("- 文件格式：CSV 或 Excel（.xlsx）")
        L.append("- 每行一例受试者，首行为列名")
        L.append("- 必须包含**分组列**（建议列名「组别」）与**主要终点列**")
        if bl.get("groups"):
            L.append(f"- 组别取值须与研究方案一致：{' / '.join(bl['groups'])}")
        if bl.get("primary_endpoint"):
            L.append(f"- 主要终点：{bl['primary_endpoint']}")
        if bl.get("sample_size_adjusted_total"):
            L.append(f"- 计划样本量：{bl['sample_size_adjusted_total']} 例")
        L.append("")

        if cols:
            L.append("## 数据模板列结构")
            L.append("")
            L.append("| 序号 | 列名 | 填写说明 |")
            L.append("| ---: | :--- | :--- |")
            note_map = {}
            for n in notes:
                if "：" in n:
                    k, v = n.split("：", 1)
                    note_map[k] = v
            for i, c in enumerate(cols, 1):
                L.append(f"| {i} | {c} | {note_map.get(c, '')} |")
            L.append("")

        if tpl_path:
            L.append(f"**数据模板已生成：** `{Path(tpl_path).name}`")
            L.append("")
            L.append(
                "该模板含「研究数据」与「填写说明」两个工作表，"
                "按列填入数据后上传即可。"
            )
            L.append("")

        L.append("## 下一步")
        L.append("")
        L.append("1. 按上述格式准备数据文件")
        L.append("2. 上传数据")
        L.append("3. 输入「**继续生成CSR**」，系统将自动完成核查、统计与报告生成")
        L.append("")
        L.append("> 前 6 个阶段的交付物已全部生成完毕，不受本阶段影响。")
        return "\n".join(L)

    # ------------------------------------------------------------------
    @staticmethod
    def _extract_ecrf_fields(ecrf_content: str) -> List[Dict[str, Any]]:
        """
        从 eCRF 交付物的 Markdown 表格中还原字段结构。

        eCRF 阶段的数据字典以表格形式呈现，此处解析出字段名、类型、
        必填属性与取值范围，用于校验上传数据并生成数据模板。
        """
        if not ecrf_content:
            return []
        import re as _re

        fields: List[Dict[str, Any]] = []
        seen = set()
        # 「终点采集字段对照」等表格是校验用的对照表，其行不是采集字段本身，
        # 若一并解析会把「主要终点」「次要终点」当成字段名。
        skip_zone = False
        for line in ecrf_content.splitlines():
            s = line.strip()
            if s.startswith("#"):
                skip_zone = any(
                    k in s for k in ("终点采集字段对照", "逻辑校验", "访视", "统计")
                )
                continue
            if skip_zone:
                continue
            if not s.startswith("|") or "---" in s:
                continue
            cells = [c.strip() for c in s.strip("|").split("|")]
            if len(cells) < 2:
                continue
            name = cells[0]
            # 跳过表头与非字段行
            if not name or name in (
                "字段名", "字段名称", "序号", "变量名", "字段",
                "终点类别", "主要终点", "次要终点", "要素", "项目",
            ):
                continue
            if _norm_key(name) in seen:
                continue
            joined = " ".join(cells)
            ftype = ""
            for t, kws in (
                ("number", ("数值", "number", "整数", "小数")),
                ("radio", ("单选", "radio", "是/否")),
                ("checkbox", ("多选", "checkbox")),
                ("date", ("日期", "date")),
                ("text", ("文本", "text", "字符")),
            ):
                if any(k in joined for k in kws):
                    ftype = t
                    break
            required = ("必填" in joined) or ("是" == cells[-1].strip())
            f: Dict[str, Any] = {
                "field_name": name,
                "field_type": ftype or "text",
                "required": required,
                "description": joined[:120],
            }
            # 取值范围
            m = _re.search(r"(\d+(?:\.\d+)?)\s*[-~至]\s*(\d+(?:\.\d+)?)", joined)
            if m and ftype == "number":
                try:
                    f["min"] = float(m.group(1))
                    f["max"] = float(m.group(2))
                except ValueError:
                    pass
            fields.append(f)
            seen.add(_norm_key(name))
        return fields

    @staticmethod
    def _format_prior_results(prior_results: Dict[str, Any]) -> str:
        """
        把前序阶段的关键结果格式化为文本，注入后续阶段的上下文。
        这是保证交付物之间数据一致（如样本量）的关键机制。
        """
        if not prior_results:
            return ""
        lines = ["=== 前序阶段已确定的结果（后续交付物必须严格引用，不得另行编造）==="]
        for key, val in prior_results.items():
            if not val:
                continue
            lines.append(f"【{key}】")
            lines.append(str(val).strip())
        return "\n".join(lines) if len(lines) > 1 else ""

    @staticmethod
    def _extract_sample_size_summary(content: str) -> str:
        """
        从样本量计算交付物中抽取关键结论，供研究方案/SAP 引用。
        优先抓取含「每组」「总样本量」「共」等字样的句子。
        """
        if not content:
            return ""
        import re as _re

        picked: List[str] = []
        # 按行扫描，保留包含样本量数字结论的行
        for line in content.splitlines():
            s = line.strip().lstrip("#*->| ").strip()
            # 原文常以「5. **最终结论**：…」这类有序列表出现，
            # lstrip 的字符集吃不掉数字编号，若不剥离，
            # 抽取结果会变成「- 5. **最终结论**：…」，
            # 被下游内联进方案正文后就是一处明显的排版噪声。
            s = _re.sub(r"^\s*\d+\s*[.)、]\s*", "", s).strip()
            if not s or len(s) > 200:
                continue
            # 命中样本量关键结论的行
            if _re.search(r"(每组|总样本量|样本量为|共需|合计|纳入).{0,30}?\d+\s*例", s):
                picked.append(s)
            elif _re.search(r"(调整后|失访).{0,20}?\d+\s*例", s):
                picked.append(s)
            if len(picked) >= 6:
                break

        if not picked:
            # 兜底：抓取所有「N 例」片段
            hits = _re.findall(r"[^。；\n]{0,40}?\d+\s*例[^。；\n]{0,20}", content)
            picked = [h.strip() for h in hits[:4]]

        return "\n".join(f"- {p}" for p in picked) if picked else ""

    # ============================================================
    # 跨阶段一致性支撑方法
    # ============================================================
    @staticmethod
    def _fill_sample_size_into_baseline(baseline: Any, content: str) -> None:
        """
        把样本量交付物中的数字回填到设计基线。

        回填后，下游所有阶段（方案/eCRF/标书/SAP/CSR）通过基线上下文
        拿到的都是同一组数字，从根本上避免各文档样本量互相矛盾。
        """
        if not content:
            return
        import re as _re

        def _find(*patterns: str) -> Optional[int]:
            for pat in patterns:
                m = _re.search(pat, content)
                if m:
                    try:
                        return int(m.group(1))
                    except (ValueError, IndexError):
                        continue
            return None

        # 表格形式：| 每组样本量 | 100 | 118 |
        m = _re.search(
            r"\|\s*每组样本量\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|", content
        )
        if m:
            baseline.sample_size_per_group = int(m.group(1))
            baseline.sample_size_adjusted_per_group = int(m.group(2))
        m = _re.search(
            r"\|\s*总样本量\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|", content
        )
        if m:
            baseline.sample_size_total = int(m.group(1))
            baseline.sample_size_adjusted_total = int(m.group(2))

        # 文字形式兜底
        if baseline.sample_size_adjusted_total is None:
            baseline.sample_size_adjusted_total = _find(
                r"计划纳入\s*\*{0,2}(\d+)\s*例",
                r"调整后总样本量[^\d]{0,10}(\d+)",
                r"共需[^\d]{0,10}(\d+)\s*例",
            )
        if baseline.sample_size_adjusted_per_group is None:
            baseline.sample_size_adjusted_per_group = _find(
                r"每组\s*(\d+)\s*例",
                r"调整后每组[^\d]{0,10}(\d+)",
            )
        if baseline.sample_size_total is None and baseline.sample_size_adjusted_total:
            baseline.sample_size_total = baseline.sample_size_adjusted_total

        # 观察性研究（RWE）衍生口径回填：这些数字与 RCT 口径语义不同，
        # 必须单独收纳，否则横向一致性校验会把它们误判为样本量矛盾。
        if baseline.sample_size_analyzable_per_group is None:
            baseline.sample_size_analyzable_per_group = _find(
                r"暴露组可分析例数[^\d]{0,12}(\d+)",
                r"每组可分析例数[^\d]{0,12}(\d+)",
                r"可分析例数[^\d]{0,12}(\d+)",
            )
        if baseline.sample_size_identify_per_group is None:
            baseline.sample_size_identify_per_group = _find(
                r"暴露组需识别例数[^\d]{0,12}(\d+)",
                r"每组需识别例数[^\d]{0,12}(\d+)",
            )
        if baseline.sample_size_identify_total is None:
            baseline.sample_size_identify_total = _find(
                r"合计需识别例数[^\d]{0,12}(\d+)",
                r"需识别[^\d]{0,10}合计[^\d]{0,10}(\d+)",
            )
        if baseline.sample_size_effective is None:
            baseline.sample_size_effective = _find(
                r"匹配后有效样本量[^\d]{0,12}(\d+)",
                r"有效样本量[^\d]{0,6}n_?eff[^\d]{0,10}(\d+)",
                r"有效样本量[^\d]{0,12}(\d+)",
            )
        if (baseline.sample_size_analyzable_total is None
                and baseline.sample_size_analyzable_per_group):
            baseline.sample_size_analyzable_total = (
                baseline.sample_size_analyzable_per_group * 2
            )

        logger.info(
            "样本量已回填基线：每组 %s / 合计 %s（含失访补偿）",
            baseline.sample_size_adjusted_per_group,
            baseline.sample_size_adjusted_total,
        )
        if baseline.has_rwe_sample_size():
            logger.info(
                "RWE 衍生口径已回填：可分析/组 %s、需识别/组 %s、"
                "需识别合计 %s、有效样本量 %s",
                baseline.sample_size_analyzable_per_group,
                baseline.sample_size_identify_per_group,
                baseline.sample_size_identify_total,
                baseline.sample_size_effective,
            )

    @staticmethod
    def _extract_sections(content: str, keys: List[str],
                          max_chars: int = 420) -> Dict[str, str]:
        """
        按标题关键字从 Markdown 交付物中定向抽取章节正文。

        相比直接截断前 N 字，可确保「终点指标」「统计分析」这类
        位于文档中后部的关键章节不会丢失。
        """
        import re as _re

        out: Dict[str, str] = {}
        if not content:
            return out
        for key in keys:
            m = _re.search(
                rf"#{{2,4}}\s*[\d.、]*\s*[^\n]*{_re.escape(key)}[^\n]*\n(.*?)"
                rf"(?=\n#{{2,4}}\s|\Z)",
                content, _re.DOTALL,
            )
            if not m:
                continue
            body = _re.sub(r"\n{3,}", "\n\n", m.group(1).strip())
            if body:
                out[key] = body[:max_chars]
        return out

    @classmethod
    def _extract_protocol_essentials(cls, content: str) -> str:
        """
        从研究方案中抽取供下游交付物引用的关键要素。

        eCRF 需要终点与随访、标书需要研究内容、SAP/CSR 需要终点与统计方法，
        因此定向抽取这几节而非截断开头。
        """
        keys = [
            "研究目的", "临床结局", "终点", "研究人群",
            "入选标准", "排除标准", "患者随访", "统计分析", "样本量",
        ]
        secs = cls._extract_sections(content, keys)
        if not secs:
            return content[:1500]
        parts = ["（以下摘自已定稿的研究方案，其他交付物必须与之保持一致）"]
        for k, v in secs.items():
            parts.append(f"◆ {k}：{v}")
        return "\n".join(parts)

    @classmethod
    def _extract_literature_essentials(cls, content: str) -> str:
        """
        从文献检索交付物中抽取供研究方案「研究背景」引用的要素。

        方案的立题依据应当建立在检索结论之上，而非泛泛而谈，
        故此处保留检索量、PICO、关键文献与证据缺口。
        """
        if not content:
            return ""
        import re as _re

        parts: List[str] = []
        # 检索概况
        m = _re.search(r"检索(?:结果|概况)[^\n]*\n((?:[^\n]+\n){0,6})", content)
        if m:
            parts.append("检索概况：" + m.group(1).strip()[:200])
        # PICO
        m = _re.search(r"###\s*PICO 分析(.*?)(?=\n###|\Z)", content, _re.DOTALL)
        if m:
            rows = [
                ln.strip() for ln in m.group(1).splitlines()
                if ln.strip().startswith("|") and "---" not in ln
            ]
            if rows:
                parts.append("PICO：" + " ".join(rows)[:300])
        # 纳入文献标题（前若干条），供方案引用既有证据
        titles = _re.findall(r"\*\*\d+\.\s*([^\n*]{10,120})\*\*", content)
        if not titles:
            titles = _re.findall(r"^\d+\.\s+([^\n]{10,120})$", content, _re.M)
        if titles:
            parts.append("代表性文献：")
            for t in titles[:5]:
                parts.append(f"  · {t.strip()[:100]}")
        # 证据缺口/结论
        for key in ("证据缺口", "研究空白", "检索结论", "小结"):
            m = _re.search(
                rf"#{{2,4}}[^\n]*{key}[^\n]*\n(.*?)(?=\n#{{2,4}}\s|\Z)",
                content, _re.DOTALL,
            )
            if m:
                parts.append(f"{key}：{m.group(1).strip()[:300]}")
                break
        if not parts:
            return content[:800]
        return "\n".join(
            ["（以下摘自本项目的文献检索结果，研究背景与立题依据应据此撰写）"]
            + parts
        )

    @classmethod
    def _extract_ecrf_essentials(cls, content: str) -> str:
        """
        从 eCRF 交付物中抽取字段清单概要，供 SAP 与 CSR 引用。

        SAP 的分析变量必须是 eCRF 实际采集的字段，
        否则会出现「计划分析的指标根本没采集」的脱节。
        """
        if not content:
            return ""
        import re as _re

        parts: List[str] = []
        # 字段总数与访视安排
        m = _re.search(r"共?\s*(\d+)\s*个字段", content)
        if m:
            parts.append(f"采集字段总数：{m.group(1)} 个")
        m = _re.search(
            r"###\s*[^\n]*访视[^\n]*\n(.*?)(?=\n###|\Z)", content, _re.DOTALL)
        if m:
            rows = [
                ln.strip() for ln in m.group(1).splitlines()
                if ln.strip().startswith("|") and "---" not in ln
            ][:6]
            if rows:
                parts.append("访视安排：" + " ".join(rows)[:260])
        # 终点采集字段对照（eCRF 阶段新增的章节）
        m = _re.search(
            r"###\s*终点采集字段对照(.*?)(?=\n###|\Z)", content, _re.DOTALL)
        if m:
            rows = [
                ln.strip() for ln in m.group(1).splitlines()
                if ln.strip().startswith("|") and "---" not in ln
            ]
            if rows:
                parts.append("终点采集字段：")
                for r in rows[:8]:
                    parts.append("  " + r[:120])
        # 疗效域字段名，供 SAP 指定分析变量
        names = _re.findall(
            r"^\|\s*([^\|]{2,40}?)\s*\|[^\n]*(?:EFFICACY|疗效)", content, _re.M)
        if names:
            parts.append("疗效相关字段：" + "、".join(n.strip() for n in names[:10]))
        if not parts:
            return content[:800]
        return "\n".join(
            ["（以下摘自本项目的 eCRF 设计，SAP 的分析变量必须是其中实际采集的字段）"]
            + parts
        )

    @classmethod
    def _extract_suitability_essentials(cls, content: str) -> str:
        """
        从数据源适用性评估中抽取供数据治理计划与 SAP 引用的要素。

        治理计划需依据评估结论确定治理重点（如哪些变量缺失严重需补充
        来源）；SAP 需依据识别出的偏倚与缺失机制设计敏感性分析。
        """
        keys = [
            "候选数据源", "相关性评估", "可靠性评估",
            "偏倚", "适用性结论", "后续措施",
        ]
        secs = cls._extract_sections(content, keys, max_chars=300)
        if not secs:
            return content[:800]
        parts = [
            "（以下摘自已完成的数据源适用性评估，"
            "数据治理计划的治理重点与 SAP 的敏感性分析须与之呼应）"
        ]
        for k, v in secs.items():
            parts.append(f"◆ {k}：{v}")
        return "\n".join(parts)

    @classmethod
    def _extract_data_plan_essentials(cls, content: str) -> str:
        """从数据管理/治理计划中抽取供 SAP 与 CSR 引用的要素"""
        keys = [
            "数据管理流程", "数据治理流程", "数据核查", "数据编码",
            "数据库锁定", "质量控制", "数据来源",
        ]
        secs = cls._extract_sections(content, keys, max_chars=260)
        if not secs:
            return content[:600]
        parts = ["（以下摘自已定稿的数据管理/治理计划，SAP 与 CSR 须与之一致）"]
        for k, v in secs.items():
            parts.append(f"◆ {k}：{v}")
        return "\n".join(parts)

    @classmethod
    def _extract_sap_essentials(cls, content: str) -> str:
        """从 SAP 中抽取供 CSR 引用的关键要素"""
        keys = [
            "研究目的", "终点", "分析集", "统计分析", "样本量",
            "缺失值", "亚组", "安全性",
        ]
        secs = cls._extract_sections(content, keys)
        if not secs:
            return content[:1500]
        parts = ["（以下摘自已定稿的统计分析计划，CSR 必须与之保持一致）"]
        for k, v in secs.items():
            parts.append(f"◆ {k}：{v}")
        return "\n".join(parts)

    # ============================================================
    # 辅助方法：生成并检查单个阶段
    # ============================================================
    async def _generate_and_check(
        self,
        message: str,
        module: str,
        project_context: str,
        prior_results: Optional[Dict[str, Any]] = None,
    ) -> tuple:
        """
        使用 HookLoopEngine 生成交付物，并使用 LoopChecker 检查质量。
        对生成和检查分别设置超时，避免 LLM 调用挂起。

        :param prior_results: 前序阶段的关键结果（如样本量），
                              供后续阶段引用以保证交付物之间数据一致
        :return: (content, loop_check_result)
        """
        import asyncio

        async with _ac_mw_ctx("autocomplete-stage", subpath=module) as _s:
            _s.extra["module"] = module
            _s.extra["has_prior_results"] = bool(prior_results)
            # 延迟导入 ChatRequest，避免在模块加载时触发 backend.main 的完整初始化
            from backend.main import ChatRequest

            # 把前序阶段结果拼进上下文，供 LLM 引用
            full_context = project_context
            if prior_results:
                prior_text = self._format_prior_results(prior_results)
                if prior_text:
                    full_context = project_context + "\n\n" + prior_text

            # 构建 ChatRequest
            chat_request = ChatRequest(
                message=message,
                module=module,
                context={
                    "auto_complete": True,
                    "project_context": full_context,
                    "prior_results": prior_results or {},
                },
            )

            # 通过引擎处理请求。
            # 超时阀值按交付物体量区分：SAP/CSR/研究方案的模板大纲有 51~104 条，
            # 提示词长、要求逐条展开子节，LLM 生成耗时远高于短交付物，
            # 统一用 120s 会导致这几份长文档必然超时并被判 0 分。
            timeout_s = gen_timeout_for(module)
            _s.extra["timeout_s"] = timeout_s
            try:
                result = await asyncio.wait_for(
                    self.engine.process(chat_request),
                    timeout=timeout_s,
                )
            except asyncio.TimeoutError:
                # 生成超时不应返回空内容——那会让该阶段既无交付物也无从判分。
                # 改为回退到该模块的「模板降级内容」，保证大纲结构完整可交付，
                # 再据此给出真实质检分。
                _s.extra["gen_timed_out"] = True
                logger.warning(
                    "阶段「%s」生成超时（%ds），回退到模板降级内容", module, timeout_s,
                )
                fallback = await self._fallback_content(module, full_context)
                if not fallback:
                    return "", {
                        "overall_passed": False,
                        "total_score": 0.0,
                        "checks": [],
                        "summary": f"生成超时（{timeout_s}秒）且无可用降级模板，请检查 LLM 服务",
                        "regenerate_needed": True,
                    }
                loop_result = await self._rule_only_check(
                    fallback, module, full_context,
                )
                loop_result["summary"] = (
                    f"（LLM 生成超时 {timeout_s}s，已回退为模板降级内容）\n"
                    + loop_result.get("summary", "")
                )
                loop_result["regenerate_needed"] = True
                return fallback, loop_result
            content = result.get("reply", "")
            _s.extra["reply_len"] = len(content)

            # 执行质量检查。
            # 质检包含 LLM 增强检查，耗时与文档长度正相关：
            # 万字级的 SAP/CSR 用 60s 几乎必然超时并退化为纯规则质检，
            # 使 LLM 语义层面的检查形同虚设。故按内容长度放宽阀值。
            check_timeout = check_timeout_for(len(content))
            _s.extra["check_timeout_s"] = check_timeout
            try:
                loop_result = await asyncio.wait_for(
                    self.loop_checker.check(
                        content=content,
                        module=module,
                        project_context=full_context,
                        # budget 比外层 wait_for 短 10s：让 LLM 层在闸门触发前主动收尾，
                        # 从而保留 LLM 已完成部分的检查结论，而不是被 wait_for 整体取消、
                        # 退化成纯规则质检（下方 except 分支）。
                        budget=check_timeout - 10.0,
                    ),
                    timeout=check_timeout,
                )
            except asyncio.TimeoutError:
                # 超时无法判定质量。此时不应直接判 0 分——那会把「规则检查本可通过、
                # 仅因 LLM 增强检查卡住」的交付物错误地打成完全不合格。
                # 改为退化执行「纯规则质检」（不依赖 LLM，耗时毫秒级）后给出结论。
                _s.extra["check_timed_out"] = True
                logger.warning(
                    "阶段「%s」质量检查超时（%ds），退化为纯规则质检",
                    module, check_timeout,
                )
                loop_result = await self._rule_only_check(content, module, full_context)
            _s.extra["check_score"] = float(loop_result.get("total_score") or 0.0)
            _s.extra["overall_passed"] = bool(loop_result.get("overall_passed"))

            return content, loop_result

    async def _fallback_content(self, module: str, project_context: str) -> str:
        """
        LLM 生成超时后的降级路径：直接调用各模块服务的模板章节方法，
        产出结构完整的大纲式交付物，避免该阶段既无内容也无从判分。

        :param module: 模块标识（如 protocol_generation / sap_generation）
        :param project_context: 项目上下文，用于提取项目名称等占位信息
        :return: 降级生成的 Markdown 内容；无可用模板时返回空字符串
        """
        # 从上下文中解析项目名称与专科，供模板填充。
        # 注意 _build_project_context 使用半角冒号（"项目名称: "），
        # 此处同时兼容全角与半角两种写法。
        name, specialty, study_type = "", "内科", "RWE"
        for line in (project_context or "").splitlines():
            s = line.strip()
            for key, setter in (
                ("项目名称", "name"),
                ("所属专科", "specialty"),
                ("研究类型", "study_type"),
            ):
                if s.startswith(key + "：") or s.startswith(key + ":"):
                    val = s.split(":", 1)[-1] if ":" in s else s.split("：", 1)[-1]
                    val = val.strip()
                    if not val:
                        continue
                    if setter == "name":
                        name = val
                    elif setter == "specialty":
                        specialty = val
                    else:
                        study_type = val
        title = name or "本研究"
        # 基线与方案分章：降级路径同样需要真实研究要素，否则 DMP/DGP
        # 的入排数据化实现、暴露与结局派生等小节只能写通用表述。
        _baseline: Dict[str, Any] = {}
        _proto_secs: List[Dict[str, str]] = []
        try:
            from backend.modules.study_baseline import (
                parse_baseline_from_context,
                parse_protocol_sections_from_context,
            )
            _baseline = parse_baseline_from_context(project_context or "")
            _proto_secs = parse_protocol_sections_from_context(
                project_context or "",
            )
        except Exception:
            pass

        try:
            sections = None
            if module == "protocol_generation":
                from backend.modules.protocol_generation.service import (
                    ProtocolGenerationService,
                )
                sections = ProtocolGenerationService()._template_sections(
                    title, specialty, study_type, title, "",
                )
            elif module == "data_plan":
                from backend.modules.data_plan.service import (
                    DataPlanService, is_rwe,
                )
                sections = DataPlanService()._template_sections(
                    title, study_type, _baseline, is_rwe(study_type),
                    {s["title"]: s["content"] for s in _proto_secs},
                )
            elif module == "data_suitability":
                from backend.modules.data_suitability.service import (
                    DataSuitabilityService,
                )
                # 原先传 {} 空基线，与上方 data_plan 传 _baseline 的做法不一致，
                # 导致降级生成的数据源适用性评估通篇【需提供】，
                # 人群、终点、暴露、随访、须识别例数全部丢失。
                sections = DataSuitabilityService()._fallback_sections(
                    title, _baseline,
                )
            elif module == "sap_generation":
                from backend.modules.sap_generation.service import (
                    SAPGenerationService,
                )
                sections = SAPGenerationService()._template_sections(
                    title, study_type, {},
                )
            elif module == "literature_search":
                # 联网检索或翻译超时时，至少落盘一份 PRISMA-S 检索策略文档，
                # 否则该阶段返回空内容，既无交付物也无从判分。
                from backend.modules.literature_search.service import (
                    LiteratureSearchService,
                )
                sections = LiteratureSearchService().fallback_sections(
                    title, specialty, study_type,
                )
            elif module == "csr_generation":
                from backend.modules.csr_generation.service import (
                    CSRGenerationService,
                )
                from backend.modules.data_plan.service import is_rwe
                # 观察性/RWE 研究必须走 STROBE + RECORD-PE 结构，
                # 否则降级路径会静默输出 ICH E3（干预性）骨架。
                sections = CSRGenerationService()._template_sections(
                    title, {}, {}, is_rwe(study_type),
                )
            elif module == "ecrf_design":
                # eCRF 服务内部已有规则引擎（_rule_generate，不依赖 LLM），
                # 但它返回结构化 dict 而非 Markdown，需在此渲染为章节。
                # 实测该阶段 LLM 超时后此前无降级分支，落盘内容长度为 0。
                # 必须传入真实基线：否则降级表单的年龄/体格范围、入排核查项、
                # 访视时点全部走通用默认值，与方案矛盾。
                sections = self._ecrf_fallback_sections(
                    title, specialty, study_type, _baseline,
                )
            elif module == "proposal_writing":
                # 标书降级：与其他模块一致地传入真实基线与方案分章，
                # 使计划例数、人群、分组、终点、统计方法与前序交付物同源；
                # 缺失项由服务标注【需提供】，不编造。
                from backend.modules.proposal_writing.service import (
                    ProposalWritingService,
                )
                sections = ProposalWritingService()._build_sections(
                    title, specialty, study_type,
                    {s["title"]: s["content"] for s in _proto_secs},
                    "", "national_fund", _baseline, "",
                )

            if sections:
                parts = []
                for sec in sections:
                    parts.append(f"## {sec.get('title', '')}")
                    parts.append("")
                    parts.append(sec.get("content", ""))
                    parts.append("")
                return "\n".join(parts)
        except Exception as exc:
            logger.warning("模块「%s」模板降级生成失败: %s", module, exc)
        return ""

    @staticmethod
    def _ecrf_fallback_sections(
        study_title: str,
        specialty: str,
        study_type: str,
        baseline: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, str]]:
        """
        eCRF 降级章节：复用 ECRFDesignService 的规则引擎产出字段与访视，
        再渲染成 Markdown 章节。

        eCRF 的字段集本身由研究类型与专科规则推导（CDISC CDASH 域划分），
        并不依赖 LLM，因此 LLM 超时时不应退化为空内容。此处输出的表格是
        真实可用的表单定义，不是占位大纲。

        基线必须一并传入：年龄与体格测量范围要由入排标准推导，入排核查项
        （IE 域）要由方案的入选/排除标准逐条派生，访视时点要由随访安排决定。
        缺少基线时这些内容会退化为通用默认值，与方案正文互相矛盾。

        :param study_title: 研究标题
        :param specialty: 专业科室，决定实验室与专科指标域
        :param study_type: 研究类型，决定是否包含随机化域与试验用药域
        :param baseline: 研究设计基线（终点、入排标准、人群、随访安排）
        :return: 章节列表（title/content），无法生成时返回空列表
        """
        from backend.modules.ecrf_design.service import ECRFDesignService

        _bl = baseline or {}
        svc = ECRFDesignService()
        data = svc._rule_generate(
            study_title, study_title, specialty, study_type, None, _bl, {},
        )
        # 方案给出真实终点时，必须替换通用占位终点字段，
        # 否则「主要疗效终点（显效/有效/无效/恶化）」与真实终点并存。
        if _bl.get("primary_endpoint") or _bl.get("secondary_endpoints"):
            data = svc._ensure_endpoint_fields(data, {
                "primary": _bl.get("primary_endpoint") or "",
                "secondary": _bl.get("secondary_endpoints") or [],
            })
        # data_dictionary 才是逐字段明细（form_schema 是 JSON Schema 结构，
        # 其 properties 为字段名到定义的映射，不便直接渲染成表格）。
        fields = data.get("data_dictionary") or []
        visits = data.get("visit_schedule") or []
        groups = data.get("form_groups") or []
        if not fields:
            return []

        def _esc(v: Any) -> str:
            return str(v if v is not None else "").replace("|", "／")

        secs: List[Dict[str, str]] = []

        # 1. 设计概述
        secs.append({
            "title": "1 eCRF 设计概述",
            "content": (
                f"- 研究名称：{study_title}\n"
                f"- 研究类型：{study_type or '【需提供】'}\n"
                f"- 专业科室：{specialty or '【需提供】'}\n"
                f"- 字段总数：{data.get('field_count', len(fields))} 个"
                f"（其中必填 {data.get('required_count', 0)} 个）\n"
                f"- 访视时点：{data.get('visit_count', len(visits))} 个\n"
                "- 规范依据：CDISC CDASH v2.1 域命名与变量约定；"
                "数据采集与核查流程遵循 ICH E6(R2) §5.5 电子数据处理要求。\n"
                "- 生成方式：规则引擎（依据研究类型与专科自动推导字段域）。"
            ),
        })

        # 2. 数据域（CDISC 域映射）——必需章节关键词「数据域」
        #    标题显式包含「数据域」以命中 LoopChecker MODULE_REQUIRED_SECTIONS。
        domain_names: Dict[str, str] = {}
        if isinstance(groups, list) and groups:
            lines = [
                "| CDISC 域编码 | 数据域名称 | 表单分组 | 字段数 | 必填数 |",
                "| --- | --- | --- | --- | --- |",
            ]
            for g in groups:
                gfields = g.get("fields") or []
                req = sum(1 for x in gfields if x.get("required"))
                domain_names[g.get("domain") or ""] = g.get("domain_name") or ""
                lines.append(
                    f"| {_esc(g.get('domain'))} "
                    f"| {_esc(g.get('domain_name'))} "
                    f"| {_esc(g.get('form_name') or g.get('domain_name'))} "
                    f"| {g.get('field_count', len(gfields))} "
                    f"| {req} |"
                )
            secs.append({
                "title": "2 数据域与表单分组结构",
                "content": "\n".join(lines),
            })

        # 3. 字段字典（按 CDISC 域分组）
        by_domain: Dict[str, List[Dict[str, Any]]] = {}
        for f in fields:
            by_domain.setdefault(f.get("cdash_domain") or "CUSTOM", []).append(f)
        parts: List[str] = []
        for domain, dfields in by_domain.items():
            cn = domain_names.get(domain) or ""
            head = f"{_esc(domain)} 域" + (f"（{_esc(cn)}）" if cn else "")
            parts.append(f"### {head} — {len(dfields)} 个字段")
            parts.append("")
            parts.append("| 字段名 | 类型 | 必填 | 说明 | 取值/单位 |")
            parts.append("| --- | --- | --- | --- | --- |")
            for f in dfields:
                opts = f.get("options")
                if isinstance(opts, list) and opts:
                    val = "、".join(_esc(o) for o in opts)
                elif f.get("unit"):
                    rng = ""
                    if f.get("min") is not None or f.get("max") is not None:
                        rng = f"（{_esc(f.get('min'))}~{_esc(f.get('max'))}）"
                    val = f"{_esc(f.get('unit'))}{rng}"
                else:
                    val = "-"
                parts.append(
                    f"| {_esc(f.get('field_name'))} "
                    f"| {_esc(f.get('field_type'))} "
                    f"| {'是' if f.get('required') else '否'} "
                    f"| {_esc(f.get('description'))} "
                    f"| {val} |"
                )
            parts.append("")
        secs.append({
            "title": "3 字段字典（CDISC CDASH 域）",
            "content": "\n".join(parts),
        })

        # 4. 访视计划
        # 服务实际输出的键名为 visit / name / timing / type / procedures，
        # 此前误读 visit_name / timepoint / forms / items，导致时点列全空、
        # 采集内容列全部渲染成「-」。
        if visits:
            lines = ["| 访视 | 访视名称 | 时点 | 采集内容 |", "| --- | --- | --- | --- |"]
            for v in visits:
                items = v.get("procedures") or []
                if isinstance(items, list):
                    items = "、".join(_esc(i) for i in items)
                lines.append(
                    f"| {_esc(v.get('visit'))} "
                    f"| {_esc(v.get('name'))} "
                    f"| {_esc(v.get('timing')) or '【需提供】'} "
                    f"| {_esc(items) or '-'} |"
                )
            secs.append({
                "title": "4 访视计划与采集时点",
                "content": "\n".join(lines),
            })

        # 5. 逻辑校验与数据质量约束
        #    标题显式包含「逻辑校验」以命中 LoopChecker 必需章节；
        #    原「数据质量控制约束」内容保持，仅在开头扩充具体逻辑校验条目。
        secs.append({
            "title": "5 逻辑校验与数据质量约束",
            "content": (
                "### 逻辑校验规则（Edit Check / Cross-field）\n\n"
                "- 日期逻辑：访视发生日期必须晚于或等于知情同意签署日期；"
                "结束访视日期必须晚于既往所有访视日期；"
                "停药日期必须晚于或等于首次给药日期。\n"
                "- 数值逻辑：年龄需在入排标准范围之内（由 IE 域校验）；"
                "HbA1c 需在 0%~20% 的合理范围内；收缩压需 > 舒张压，且差值 > 20mmHg。\n"
                "- 分支逻辑：若「是否发生不良事件」= 是，则 AE 起始日期、"
                "AE 术语、严重程度、与试验药物关系 4 项 必填；"
                "若「是否随机化」= 是，则 试验用药品编号、分组、首次给药日期 必填。\n"
                "- 一致性逻辑：受试者性别与性别相关采集项一致；"
                "出生年月与入组时计算年龄之差 ≤1；"
                "访视窗偏移 > ±7 天时自动触发访视违背记录。\n"
                "- 范围越界逻辑：所有数值字段的 min/max 边界命中时自动触发疑问，"
                "由研究者在线确认并留痕。\n\n"
                "### 数据质量控制约束\n\n"
                "- 必填校验：标记为必填的字段在表单提交前强制校验，"
                "缺失时阻断保存并提示具体字段。\n"
                "- 稽查轨迹：所有字段修改保留修改人、修改时间、修改前后值，"
                "符合 ICH E6(R2) §5.5.3 要求。\n"
                "- 数据质疑（Query）：核查发现的疑问以电子质疑形式发送至中心，"
                "关闭前须由研究者响应。\n"
                "- 编码字典：不良事件按 MedDRA 编码，合并用药按 WHO-DD 编码，"
                "版本号在数据管理计划中锁定。\n"
                "- 缺失补录：缺失率 > 5% 的关键字段（疗效终点、给药记录、AE）"
                "自动进入数据经理核查清单。"
            ),
        })
        return secs

    async def _rule_only_check(
        self, content: str, module: str, project_context: str,
    ) -> Dict[str, Any]:
        """
        纯规则质检：使用不带 LLM 的 LoopChecker 实例，
        跳过所有需要调用 LLM 的检查项，只跑本地规则检查。
        用于 LLM 不可用或质检超时时给出可信的降级结论。
        """
        import asyncio
        from backend.core.loop_checker import LoopChecker

        try:
            rule_checker = LoopChecker(llm_service=None)
            result = await asyncio.wait_for(
                rule_checker.check(
                    content=content, module=module,
                    project_context=project_context,
                ),
                timeout=20,
            )
            # 标注结论来源，便于用户理解得分口径
            result["summary"] = (
                "（LLM 增强检查不可用，以下为纯规则质检结果）\n"
                + result.get("summary", "")
            )
            result["rule_only"] = True
            return result
        except Exception as exc:
            logger.warning("纯规则质检失败: %s", exc)
            return {
                "overall_passed": False,
                "total_score": 0.0,
                "checks": [],
                "summary": f"质量检查无法完成：{exc}",
                "regenerate_needed": True,
                "rule_only": True,
            }

    # ============================================================
    # 辅助方法：构建重新生成消息
    # ============================================================
    def _build_retry_message(
        self,
        original_message: str,
        loop_result: Dict[str, Any],
    ) -> str:
        """
        根据质量检查结果构建重新生成的消息，提示 LLM 改进问题并补齐缺失内容。

        与「只看未通过维度的 issues」的旧实现不同，这里同时回收各维度的
        `suggestions`（尤其是「LLM补充」给出的「待补充内容」清单）：
        这些维度即使已「通过」（分数 ≥ 其最低达标分）也仍有改进空间，
        若不回灌，补充闭环就无法把它们收敛到满分。
        另按「LLM补充」的子维度逐条列出未达 100% 的项，让 LLM 明确知道
        是哪一维没到满分、该针对性补强什么。
        """
        issue_lines: List[str] = []
        supplement_lines: List[str] = []
        dim_lines: List[str] = []
        for check in loop_result.get("checks", []) or []:
            label = check.get("label") or check.get("name", "")
            score = float(check.get("score", 0.0) or 0.0)
            issues = list(check.get("issues", []) or [])
            suggestions = list(check.get("suggestions", []) or [])

            # 未通过：列出具体问题（原有行为）
            if not check.get("passed", False):
                for item in issues[:3]:
                    issue_lines.append(f"- 【{label}】{item}")

            # 未满分且给出了可执行的改进/补充条目：作为「待补充内容」回灌，
            # 推动该维度在下一轮补全（含已通过但未满分的「LLM补充」）。
            if score < 100.0:
                for item in (suggestions or issues)[:6]:
                    supplement_lines.append(f"- 【{label}】{item}")

        # 逐子维度列出「LLM补充」未达通过线的项（如「事实真实性 80%」）。
        for gap in llm_supplement_dim_gaps(loop_result):
            dim_lines.append(
                f"- 【{gap['label']}】当前 {gap['score']:.0f}%，"
                f"须提升至 {gap['threshold']:.0f}%"
            )

        retry_hint = ""
        if issue_lines or supplement_lines or dim_lines:
            retry_hint = (
                "\n\n上一次生成的内容仍有改进空间。请在不删减已有有效内容的前提下"
                "重写并补全，使其达到满分：\n"
            )
            if issue_lines:
                retry_hint += "【需修正的问题】\n" + "\n".join(issue_lines[:6]) + "\n"
            if dim_lines:
                retry_hint += (
                    "【待达标维度】以下子维度尚未达到 100%，请针对性补强对应内容：\n"
                    + "\n".join(dim_lines[:8])
                    + "\n"
                )
            if supplement_lines:
                retry_hint += (
                    "【需补充的内容】以下条目必须逐条落实到正文中（尤其「LLM补充」"
                    "建议的专业性、逻辑性、数据准确性内容），补充后不应再有缺失：\n"
                    + "\n".join(supplement_lines[:10])
                    + "\n"
                )
            retry_hint += "请确保内容完整、专业，包含具体数据和方法描述。"

        return original_message + retry_hint

    # ============================================================
    # 辅助方法：获取项目信息
    # ============================================================
    def _get_project_info(self, project_id: str) -> Optional[Dict[str, Any]]:
        """
        从数据库获取项目信息。

        :param project_id: 项目 ID（字符串形式）
        :return: 项目信息字典，不存在时返回 None
        """
        try:
            from backend.modules.project_management.service import get_project_service
            from backend.database.connection import SessionLocal

            # 将字符串 ID 转为整数
            try:
                pid = int(project_id)
            except (ValueError, TypeError):
                logger.warning("项目 ID 格式无效: %s", project_id)
                return None

            svc = get_project_service()
            db = SessionLocal()
            try:
                project = svc.get_project(db, pid)
                return project
            finally:
                db.close()
        except Exception as exc:
            logger.exception("获取项目信息失败: %s", exc)
            return None

    # ============================================================
    # 辅助方法：构建项目上下文
    # ============================================================
    def _build_project_context(self, project_info: Dict[str, Any]) -> str:
        """
        根据项目信息构建上下文字符串，用于注入 LLM 和 LoopChecker。

        格式与 ResearchAgent._build_project_context 保持一致。
        """
        parts = ["\n\n=== 当前科研项目上下文（强制约束）==="]

        now = datetime.now()
        date_str = now.strftime("%Y年%m月%d日")
        parts.append(f"当前日期: {date_str}")

        name = project_info.get("name", "")
        if name:
            parts.append(f"项目名称: {name}")

        desc = project_info.get("description", "")
        if desc:
            parts.append(f"项目描述: {desc}")
        else:
            parts.append("项目描述: (未填写，请根据项目名称推断研究方向)")

        specialty = project_info.get("specialty", "")
        if specialty:
            parts.append(f"所属专科: {specialty}")

        study_type = project_info.get("study_type", "")
        if study_type:
            parts.append(f"研究类型: {study_type}")

        status = project_info.get("status", "")
        if status:
            status_map = {
                "draft": "草稿(设计阶段)",
                "active": "活跃(执行阶段)",
                "archived": "已归档",
            }
            parts.append(f"项目状态: {status_map.get(status, status)}")

        return "\n".join(parts)

    # ============================================================
    # 辅助方法：过滤阶段
    # ============================================================
    # 阶段别名表：把调用方传入的阶段名归一到当前研究类型下的实际阶段名。
    #
    # 背景：第 4/5/7 步的阶段名随研究类型变化（如 RWE 的第 7 步叫
    # 「真实世界研究报告」而非「CSR研究报告」）。若调用方按固定名称
    # 请求续跑，精确匹配会失败并把该阶段判为 skipped——CSR 续跑就
    # 曾因此永不执行。这里统一按模块归一，避免名称耦合。
    STAGE_ALIASES: Dict[str, str] = {
        # 第 7 步：报告
        "CSR研究报告": "csr_generation",
        "CSR": "csr_generation",
        "csr": "csr_generation",
        "临床研究报告": "csr_generation",
        "真实世界研究报告": "csr_generation",
        "研究报告": "csr_generation",
        # 第 5 步：数据计划
        "数据管理计划": "data_plan",
        "数据治理计划": "data_plan",
        # 第 4 步：数据采集/评估
        "eCRF设计": "ecrf_design",
        "数据源适用性评估": "data_suitability",
        # 第 8 步：标书
        "课题标书": "proposal_writing",
        "标书": "proposal_writing",
        "课题申请书": "proposal_writing",
    }

    def _filter_stages(
        self, stages: Optional[List[str]],
        resolved_stages: Optional[List[Dict[str, Any]]] = None,
    ) -> Optional[List[str]]:
        """
        根据用户指定的阶段名称列表过滤，返回**当前研究类型下的实际阶段名**。

        支持按别名/模块归一：调用方传「CSR研究报告」时，
        若当前项目为 RWE（第 7 步实际叫「真实世界研究报告」），
        也能正确命中，不会被误判为 skipped。

        :param stages: 调用方指定的阶段名（None 表示执行全部）
        :param resolved_stages: 当前研究类型下已解析的阶段定义
        :return: 实际阶段名列表；None 表示全部执行
        """
        if stages is None:
            return None

        normalized = [s.strip() for s in stages if s and s.strip()]
        if not normalized:
            return None

        if not resolved_stages:
            return normalized

        actual_names = {s["stage"] for s in resolved_stages}
        # 模块 -> 实际阶段名
        mod_to_name = {s["module"]: s["stage"] for s in resolved_stages}

        out: List[str] = []
        for want in normalized:
            # 1) 已经是当前流程中的实际阶段名
            if want in actual_names:
                out.append(want)
                continue
            # 2) 通过别名表映射到模块，再取该模块的实际阶段名
            mod = self.STAGE_ALIASES.get(want)
            if mod and mod in mod_to_name:
                actual = mod_to_name[mod]
                out.append(actual)
                logger.info(
                    "续跑阶段名归一：「%s」-> 「%s」（module=%s）",
                    want, actual, mod,
                )
                continue
            # 3) 调用方直接传了模块名
            if want in mod_to_name:
                out.append(mod_to_name[want])
                continue
            # 4) 无法归一：保留原值（后续会被判为 skipped 并留下日志）
            logger.warning(
                "指定的阶段「%s」在当前研究类型的流程中不存在，可选：%s",
                want, sorted(actual_names),
            )
            out.append(want)

        return out or None

    # ============================================================
    # 辅助方法：生成总体摘要
    # ============================================================
    def _build_summary(
        self,
        project_name: str,
        total: int,
        completed: int,
        failed: int,
        skipped: int,
        overall_score: float,
        stages_detail: List[Dict[str, Any]],
    ) -> str:
        """生成自动完成报告的摘要文本"""
        lines = [
            f"项目「{project_name}」自动完成报告",
            f"总阶段数：{total}",
            f"已完成：{completed}，未通过：{failed}，已跳过：{skipped}",
            f"总体质量得分：{overall_score:.1f}/100",
            "",
        ]

        # 列出未通过的阶段
        failed_stages = [
            s for s in stages_detail if s.get("status") == "failed"
        ]
        if failed_stages:
            lines.append(f"需要重新生成的阶段（{len(failed_stages)} 个）：")
            for s in failed_stages:
                loop_check = s.get("loop_check") or {}
                score = loop_check.get("total_score", 0)
                lines.append(f"  - {s['stage']}（{s['module']}）：得分 {score:.1f}")
        else:
            lines.append("所有阶段均已通过质量检查。")

        # 添加交付物文件路径信息
        saved_files = [s for s in stages_detail if s.get("file_path")]
        if saved_files:
            lines.append("")
            lines.append(f"交付物文件已保存（{len(saved_files)} 个）：")
            output_dir = get_project_output_dir(project_name, None)
            lines.append(f"  目录：{output_dir}")
            for s in saved_files:
                lines.append(f"  - {s['stage']}：{s['file_path']}")

        return "\n".join(lines)


# ============================================================
# 单例管理
# ============================================================
_auto_complete_service: Optional[ProjectAutoComplete] = None


def get_auto_complete_service() -> ProjectAutoComplete:
    """获取 ProjectAutoComplete 单例实例"""
    global _auto_complete_service
    if _auto_complete_service is None:
        _auto_complete_service = ProjectAutoComplete()
    return _auto_complete_service
