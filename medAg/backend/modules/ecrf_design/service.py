"""
eCRF 自动生成服务 (R013)

根据研究方案/研究想法自动生成完整的电子病例报告表 (eCRF):
  - 自动推断采集域 (人口学/入组/生命体征/实验室/疗效/安全性)
  - 按研究类型 (RCT/队列/病例对照/横断面) 生成对应字段
  - 按学科专科补充专科特色指标
  - 自动生成访视计划 (Schedule of Assessments)
  - 生成 JSON Schema 表单定义 + 数据字典 + CDISC CDASH 合规标注

LLM 可用时调用 LLM 智能生成; 不可用时使用规则模板引擎生成。
"""
import re
import logging
from typing import Any, Dict, List, Optional

from backend.config import settings
from backend.modules.ecrf_design.disease import compose_disease_layer

logger = logging.getLogger(__name__)


def _to_dict(req: Any) -> Dict[str, Any]:
    if hasattr(req, "model_dump"):
        return req.model_dump()
    if isinstance(req, dict):
        return dict(req)
    if hasattr(req, "__dict__"):
        return vars(req)
    return {}


# 字段类型 → JSON Schema 类型映射
_TYPE_MAP: Dict[str, Dict[str, Any]] = {
    "text": {"type": "string"},
    "textarea": {"type": "string", "format": "textarea"},
    "number": {"type": "number"},
    "integer": {"type": "integer"},
    "date": {"type": "string", "format": "date"},
    "datetime": {"type": "string", "format": "date-time"},
    "time": {"type": "string", "format": "time"},
    "boolean": {"type": "boolean"},
    "checkbox": {"type": "boolean"},
    "select": {"type": "string"},
    "radio": {"type": "string"},
    "multiselect": {"type": "array", "items": {"type": "string"}},
}

# CDISC CDASH 域映射
_CDash_DOMAIN: Dict[str, str] = {
    "受试者编号": "DM", "姓名缩写": "DM", "年龄": "DM", "性别": "DM",
    "民族": "DM", "职业": "DM", "受教育程度": "DM", "婚姻状况": "DM",
    "入组日期": "DM", "签署知情同意日期": "DM", "随机化日期": "DM",
    "随机化分组": "DM", "研究终止日期": "DM", "研究终止原因": "DM",
    "身高": "SC", "体重": "SC", "BMI": "SC", "腰围": "SC", "臀围": "SC",
    "收缩压": "VS", "舒张压": "VS", "心率": "VS", "体温": "VS",
    "呼吸频率": "VS", "血氧饱和度": "VS",
    "血红蛋白": "LB", "白细胞计数": "LB", "血小板计数": "LB",
    "中性粒细胞": "LB", "淋巴细胞": "LB", "谷丙转氨酶": "LB",
    "谷草转氨酶": "LB", "总胆红素": "LB", "肌酐": "LB",
    "尿素氮": "LB", "空腹血糖": "LB", "糖化血红蛋白": "LB",
    "总胆固醇": "LB", "甘油三酯": "LB", "低密度脂蛋白": "LB",
    "高密度脂蛋白": "LB", "尿蛋白": "LB", "尿微量白蛋白": "LB",
    "eGFR": "LB", "C反应蛋白": "LB", "血沉": "LB",
    "不良事件": "AE", "严重不良事件": "AE", "不良事件开始日期": "AE",
    "不良事件结束日期": "AE", "不良事件严重程度": "AE",
    "不良事件与试验药物关系": "AE", "不良事件转归": "AE",
    "合并用药": "CM", "合并用药名称": "CM", "合并用药剂量": "CM",
    "合并用药频率": "CM", "合并用药开始日期": "CM",
    "疗效评价": "EFFICACY", "主要疗效终点": "EFFICACY",
    "次要疗效终点": "EFFICACY", "客观缓解率": "EFFICACY",
    "无进展生存期": "EFFICACY", "总生存期": "EFFICACY",
    "依从性评估": "COMP", "药物依从性": "COMP",
    "试验药物名称": "EX", "给药剂量": "EX", "给药频率": "EX",
    "给药途径": "EX", "给药日期": "EX", "给药时间": "EX",
}

# 无方案终点定义时才使用的通用占位疗效字段。
# 一旦方案给出真实终点，这些字段必须从 eCRF 中移除，
# 否则「显效/有效/无效/恶化」四级评价与真实终点并存、互相矛盾。
_PLACEHOLDER_ENDPOINT_FIELDS = frozenset({
    "主要疗效终点",
    "次要疗效终点",
    "疗效评价",
})

# 专科 / 适应症关键词 → 专科键。
#
# eCRF 字段此前只由「专业领域」输入框决定，而该框默认值恒为「内科」，
# 于是同一研究类型下无论研究想法怎么写，字段都落在同一套通用模板上
# （即用户反馈的「每次生成的都一样」）。这里建立「关键词 → 专科键」映射，
# 把研究想法/标题里的适应症词也纳入判定：专业领域未明确时由研究想法
# 推断专科，专业领域已明确时以专业领域为准，研究想法只用于补充组合指标。
_SPECIALTY_KEYWORDS: Dict[str, tuple] = {
    "CARDIOLOGY": (
        "心内", "心血管", "心衰", "心力衰竭", "高血压", "冠心病", "心绞痛",
        "心肌梗死", "心梗", "房颤", "心律失常", "cardiolog", "heart failure",
    ),
    "ENDOCRINE": (
        "内分泌", "糖尿病", "血糖", "甲状腺", "甲亢", "甲减", "肥胖",
        "代谢综合征", "多囊卵巢", "diabet", "thyroid",
    ),
    "NEPHROLOGY": (
        "肾内", "肾脏", "肾病", "肾衰", "肾功能不全", "蛋白尿", "透析",
        "肾炎", "nephro", "kidney",
    ),
    "ONCOLOGY": (
        "肿瘤", "癌", "白血病", "淋巴瘤", "oncolog", "cancer", "carcinoma",
        "tumor", "tumour",
    ),
    "NEUROLOGY": (
        "神经", "卒中", "脑梗", "脑出血", "癫痫", "帕金森", "阿尔茨海默",
        "认知障碍", "痴呆", "偏头痛", "neuro", "stroke", "epilep",
    ),
    "RESPIRATORY": (
        "呼吸", "哮喘", "慢阻肺", "copd", "肺纤维化", "肺功能", "肺炎",
        "respirator", "asthma",
    ),
    "GASTROENTEROLOGY": (
        "消化", "胃肠", "胃炎", "胃溃疡", "肝硬化", "炎症性肠病", "克罗恩",
        "溃疡性结肠炎", "脂肪肝", "gastro", "ibd",
    ),
    "DERMATOLOGY": (
        "皮肤", "银屑病", "牛皮癣", "湿疹", "特应性皮炎", "白癜风", "痤疮",
        "荨麻疹", "皮炎", "dermat", "psoriasis", "eczema",
    ),
    "RHEUMATOLOGY": (
        "风湿", "类风湿", "红斑狼疮", "狼疮", "强直性脊柱炎", "痛风",
        "干燥综合征", "骨关节炎", "rheumat", "lupus",
    ),
    "PSYCHIATRY": (
        "精神", "抑郁", "焦虑", "失眠", "双相", "精神分裂", "心理",
        "psych", "depress", "anxiety",
    ),
    "INFECTIOUS": (
        "感染", "乙肝", "丙肝", "病毒性肝炎", "肝炎", "结核", "艾滋病",
        "hiv", "新冠", "covid", "infect", "hepatitis",
    ),
    "HEMATOLOGY": (
        "血液", "贫血", "血友病", "骨髓", "血小板减少", "白细胞减少",
        "hematol", "anemia",
    ),
    "OPHTHALMOLOGY": (
        "眼科", "青光眼", "白内障", "黄斑", "干眼", "视网膜", "视力",
        "ophthalm", "glaucoma",
    ),
    "ORTHOPEDICS": (
        "骨科", "骨质疏松", "骨折", "腰椎", "颈椎", "脊柱", "关节置换",
        "orthoped", "osteoporo",
    ),
}

# 专科键 → 展示用专科名。专业领域输入框为通用值（如默认的「内科」）而
# 由研究想法推断出专科时，用它替换展示，使生成结果与字段口径一致。
_SPECIALTY_DISPLAY: Dict[str, str] = {
    "CARDIOLOGY": "心血管内科",
    "ENDOCRINE": "内分泌科",
    "NEPHROLOGY": "肾内科",
    "ONCOLOGY": "肿瘤科",
    "NEUROLOGY": "神经内科",
    "RESPIRATORY": "呼吸内科",
    "GASTROENTEROLOGY": "消化内科",
    "DERMATOLOGY": "皮肤科",
    "RHEUMATOLOGY": "风湿免疫科",
    "PSYCHIATRY": "精神心理科",
    "INFECTIOUS": "感染科",
    "HEMATOLOGY": "血液科",
    "OPHTHALMOLOGY": "眼科",
    "ORTHOPEDICS": "骨科",
}

# 视为「未指定专科」的通用值：命中时允许用研究想法推断的专科替换
_GENERIC_SPECIALTIES = frozenset({"", "内科", "全科", "通用", "其他", "未指定", "无"})

# 具体适应症关键词 → 组合补充字段。
# 专业领域只能给出一个专科，而研究想法常同时涉及多个适应症
# （如「2 型糖尿病合并心力衰竭」）。按研究想法中的适应症词追加对应
# 疗效/评估字段，使字段组合随想法变化，而不是固定一套模板。
# 追加时按字段名去重，不会与专科分支或实验室域重复。
_INDICATION_FIELDS: tuple = (
    (("高血压", "hypertension"), (
        {"field_name": "血压达标率", "field_type": "select", "description": "血压是否达标（<140/90mmHg）", "options": ["达标", "未达标"], "domain": "EFFICACY"},
        {"field_name": "24小时动态血压", "field_type": "number", "description": "平均24h动态收缩压", "min": 60, "max": 260, "unit": "mmHg", "domain": "EFFICACY"},
    )),
    (("心力衰竭", "心衰", "heart failure"), (
        {"field_name": "NT-proBNP", "field_type": "number", "description": "N末端B型利钠肽前体", "min": 0, "max": 35000, "unit": "pg/mL", "domain": "EFFICACY"},
        {"field_name": "6分钟步行距离", "field_type": "number", "description": "6MWT", "min": 0, "max": 800, "unit": "m", "domain": "EFFICACY"},
    )),
    (("糖尿病", "diabet"), (
        {"field_name": "HbA1c达标率", "field_type": "select", "description": "HbA1c是否达标(<7.0%)", "options": ["达标", "未达标"], "domain": "EFFICACY"},
        {"field_name": "低血糖事件次数", "field_type": "integer", "description": "研究期间低血糖发生次数", "min": 0, "max": 100, "unit": "次", "domain": "EFFICACY"},
    )),
    (("高脂血症", "高血脂", "血脂异常"), (
        {"field_name": "LDL-C达标率", "field_type": "select", "description": "LDL-C是否达标", "options": ["达标", "未达标"], "domain": "EFFICACY"},
    )),
    (("银屑病", "牛皮癣", "psoriasis"), (
        {"field_name": "PASI评分", "field_type": "number", "description": "银屑病面积与严重程度指数", "min": 0, "max": 72, "domain": "EFFICACY"},
        {"field_name": "皮损面积(BSA)", "field_type": "number", "description": "体表受累面积百分比", "min": 0, "max": 100, "unit": "%", "domain": "EFFICACY"},
    )),
    (("类风湿", "rheumatoid"), (
        {"field_name": "DAS28评分", "field_type": "number", "description": "28关节疾病活动评分", "min": 0, "max": 10, "domain": "EFFICACY"},
        {"field_name": "关节肿胀数", "field_type": "integer", "description": "28关节中肿胀关节数", "min": 0, "max": 28, "domain": "EFFICACY"},
    )),
    (("哮喘", "asthma"), (
        {"field_name": "ACT评分", "field_type": "integer", "description": "哮喘控制测试", "min": 5, "max": 25, "domain": "EFFICACY"},
        {"field_name": "急性发作次数", "field_type": "integer", "description": "研究期间哮喘急性发作次数", "min": 0, "max": 100, "unit": "次", "domain": "EFFICACY"},
    )),
    (("慢阻肺", "慢性阻塞性肺疾病", "copd"), (
        {"field_name": "CAT评分", "field_type": "integer", "description": "COPD评估测试", "min": 0, "max": 40, "domain": "EFFICACY"},
        {"field_name": "年急性加重次数", "field_type": "number", "description": "过去一年急性加重次数", "min": 0, "max": 50, "unit": "次", "domain": "EFFICACY"},
    )),
    (("抑郁", "depress"), (
        {"field_name": "HAMD-17评分", "field_type": "integer", "description": "汉密尔顿抑郁量表17项", "min": 0, "max": 52, "domain": "EFFICACY"},
        {"field_name": "PHQ-9评分", "field_type": "integer", "description": "患者健康问卷抑郁量表", "min": 0, "max": 27, "domain": "EFFICACY"},
    )),
    (("骨质疏松", "osteoporo"), (
        {"field_name": "骨密度T值", "field_type": "number", "description": "腰椎骨密度T值", "min": -6, "max": 4, "domain": "EFFICACY"},
    )),
    (("贫血", "anemia"), (
        {"field_name": "血红蛋白变化值", "field_type": "number", "description": "血红蛋白较基线变化", "unit": "g/L", "domain": "EFFICACY"},
    )),
)

# 「次要终点为 …」句式抽取（与 study_baseline 的主要终点抽取同源）。
# 只在研究想法/标题给出明示句式时取值，读不到就返回空列表。
_SECONDARY_EP_PATTERNS = (
    r"次要(?:研究|疗效)?(?:终点|结局|指标)(?:指标)?(?:为|是|定义为|设定为|采用)[：:]?\s*(.+)",
    r"次要(?:研究|疗效)?(?:终点|结局|指标)(?:指标)?[：:]\s*(.+)",
)
# 次要终点之后常紧接的其他要素，须在此截断，避免把其后的内容吞进来
_SECONDARY_EP_STOPS = (
    "主要终点", "主要研究终点", "主要疗效终点", "安全性终点", "探索性终点",
    "样本量", "统计方法", "入选标准", "排除标准",
)
_SECONDARY_EP_SPLIT = re.compile(r"[、,，;；。]|以及|和|及")


class ECRFDesignService:
    """eCRF 自动生成服务"""

    async def design(self, req: Any) -> Dict[str, Any]:
        """根据研究信息自动生成 eCRF"""
        p = _to_dict(req)
        study_title = p.get("study_title") or ""
        research_idea = p.get("research_idea") or ""
        specialty = p.get("specialty") or "内科"
        study_type = p.get("study_type") or "RCT"
        protocol = p.get("protocol") or {}
        visit_schedule = p.get("visit_schedule")
        # 研究设计基线。eCRF 的年龄/体格范围、入排标准核查项、访视时点
        # 都必须由基线推导，否则表单会与方案互相矛盾。
        baseline: Dict[str, Any] = p.get("baseline") or {}
        sample_size_result: Dict[str, Any] = p.get("sample_size_result") or {}
        # 可选：调用方显式指定病种 ID（如由前端下拉选择）；未指定时按文本识别
        disease_id: Optional[str] = p.get("disease_id")

        # 上传的研究方案文档（pdf/docx/md）：保守抽取设计要素补进 baseline。
        # 只补空缺、不覆盖调用方已给的值；抽取不到的键完全不写入，
        # 因此不会给 eCRF 引入方案里并不存在的入排标准或随访时点。
        protocol_document: Dict[str, Any] = p.get("protocol_document") or {}
        protocol_text = str(protocol_document.get("content") or "").strip()
        protocol_sections: List[Dict[str, str]] = []
        protocol_filled: List[str] = []
        if protocol_text:
            try:
                from backend.modules.doc_ingest import (
                    split_sections, extract_protocol_baseline, merge_baseline,
                    guess_title,
                )
                protocol_sections = split_sections(protocol_text)
                extra = extract_protocol_baseline(protocol_text, protocol_sections)
                baseline, protocol_filled = merge_baseline(baseline, extra)
                if not study_title:
                    study_title = guess_title(protocol_text) or study_title
                logger.info(
                    "eCRF 从上传方案补入基线键 %s（切分 %d 节）",
                    protocol_filled, len(protocol_sections),
                )
            except Exception as exc:
                logger.warning("上传研究方案解析失败，忽略该文档: %s", exc)
                protocol_sections = []
                protocol_filled = []
        # 研究设计基线中的终点定义。eCRF 必须为方案定义的每个终点
        # 设置对应采集字段，否则该终点在数据库中无处落地。
        endpoints = p.get("endpoints") or {}
        # 调用方只传 baseline 时，同样要能拿到终点定义
        if not endpoints and baseline:
            if baseline.get("primary_endpoint") or baseline.get("secondary_endpoints"):
                endpoints = {
                    "primary": baseline.get("primary_endpoint") or "",
                    "secondary": baseline.get("secondary_endpoints") or [],
                }
        # 专科/研究类型同样以基线为准（基线来自项目本身，参数可能是默认值）
        if baseline.get("specialty"):
            specialty = baseline["specialty"]
        if baseline.get("study_type"):
            study_type = baseline["study_type"]

        # 如果有 protocol，从中提取信息
        if protocol and not study_title:
            study_title = protocol.get("title", "")
        if protocol and not research_idea:
            research_idea = protocol.get("research_idea", "")

        # 研究想法/标题中显式写明的「主要终点为…」「次要终点为…」等表述，
        # 补进 endpoints，使真实终点字段替换通用占位块。抽取器只在有明示
        # 句式时取值，读不到就保持原样、绝不凭空编造终点。
        if not endpoints:
            idea_for_ep = (research_idea or "").strip() or (study_title or "").strip()
            if idea_for_ep:
                primary_ep = ""
                try:
                    from backend.modules.study_baseline import extract_primary_endpoint
                    primary_ep = extract_primary_endpoint(idea_for_ep) or ""
                except Exception as exc:
                    logger.debug("从研究想法抽取主要终点失败: %s", exc)
                secondary_ep = self._extract_secondary_endpoints(idea_for_ep)
                if primary_ep or secondary_ep:
                    endpoints = {"primary": primary_ep, "secondary": secondary_ep}
                    logger.info(
                        "eCRF 从研究想法抽取终点: 主要=%s 次要=%s",
                        primary_ep or "（无）", secondary_ep or "（无）",
                    )

        # 尝试 LLM 生成
        try:
            from backend.core.llm_service import LLMService
            llm = LLMService()
            if llm.is_available():
                result = await self._llm_generate(
                    llm, study_title, research_idea, specialty,
                    study_type, protocol, visit_schedule,
                    baseline, sample_size_result, protocol_sections, disease_id,
                )
                return self._ensure_endpoint_fields(result, endpoints)
        except Exception as exc:
            logger.warning("eCRF LLM 生成失败，回退规则引擎: %s", exc)

        # 规则引擎自动生成
        result = self._rule_generate(
            study_title, research_idea, specialty, study_type, visit_schedule,
            baseline, sample_size_result, disease_id,
        )
        return self._ensure_endpoint_fields(result, endpoints)

    # ------------------------------------------------------------------
    def _ensure_endpoint_fields(
        self, result: Dict[str, Any], endpoints: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        校验并补齐终点采集字段。

        按专科生成的通用字段（如「主要疗效终点」）无法承载方案中
        具体的终点定义（如「IGA 评分达到 0 或 1 的患者比例」），
        故按终点描述派生专属字段，保证 eCRF 与方案终点一一对应。

        方案已给出真实终点时，通用占位终点字段必须先删除：否则
        「主要疗效终点（显效/有效/无效/恶化）」与真实终点字段并存，
        研究者面对两套互相矛盾的疗效采集项。
        """
        if not result or not endpoints:
            return result

        primary = (endpoints.get("primary") or "").strip()
        secondary = [s for s in (endpoints.get("secondary") or []) if s]
        if not primary and not secondary:
            return result

        fields: List[Dict[str, Any]] = list(result.get("data_dictionary") or [])

        # 1) 删除通用占位终点字段
        kept: List[Dict[str, Any]] = []
        removed = 0
        for f in fields:
            if str(f.get("field_name", "")).strip() in _PLACEHOLDER_ENDPOINT_FIELDS:
                removed += 1
                continue
            kept.append(f)
        fields = kept

        # 2) 判断是否已有真实承载字段。仅比对字段名：通用字段的 description
        #    含「疗效」「终点」等泛化词，若纳入比对会误判为已覆盖而漏采终点。
        existing = " ".join(str(f.get("field_name", "")) for f in fields)

        added: List[Dict[str, Any]] = []
        for cat, ep in (
            [("主要", primary)] + [("次要", s) for s in secondary]
        ):
            if not ep:
                continue
            # 已有承载该终点的字段则跳过
            kws = [
                k for k in re.findall(r"[A-Za-z]{3,}|[\u4e00-\u9fa5]{2,}", ep)
                if len(k) >= 2
            ][:4]
            if kws and any(k in existing for k in kws):
                continue

            # 依据终点描述推断字段类型
            if any(k in ep for k in ("比例", "率", "达到", "应答", "缓解")):
                # 二分类终点：采集是否达标 + 具体测量值
                base_name = re.sub(r"的?患者?比例|的比例|率$", "", ep).strip()
                added.append({
                    "field_name": f"{base_name[:28]}（是否达标）",
                    "field_type": "radio",
                    "description": f"{cat}终点：{ep}",
                    "options": ["是", "否"],
                    "required": cat == "主要",
                    "domain": "EFFICACY",
                })
            elif any(k in ep for k in ("变化", "评分", "值", "水平")):
                added.append({
                    "field_name": f"{ep[:30]}",
                    "field_type": "number",
                    "description": f"{cat}终点：{ep}",
                    "required": cat == "主要",
                    "domain": "EFFICACY",
                })
            else:
                added.append({
                    "field_name": f"{ep[:30]}",
                    "field_type": "text",
                    "description": f"{cat}终点：{ep}",
                    "required": cat == "主要",
                    "domain": "EFFICACY",
                })

            # 二分类终点同时采集原始测量值，便于复核与敏感性分析
            m = re.search(r"(IGA|EASI|PASI|DLQI|NRS|VAS|SCORAD)", ep, re.I)
            if m:
                sc = m.group(1).upper()
                if f"{sc}评分" not in existing:
                    added.append({
                        "field_name": f"{sc}评分",
                        "field_type": "number",
                        "description": f"{sc}量表原始评分（用于计算{cat}终点）",
                        "min": 0,
                        "max": 100 if sc in ("EASI", "PASI", "SCORAD") else 30,
                        "required": cat == "主要",
                        "domain": "EFFICACY",
                    })

        if added or removed:
            fields.extend(added)
            # 字段集合变化后，schema / 分组 / 计数必须同步重建，
            # 否则表单渲染仍按旧字段集，真实终点字段无处录入。
            self._refresh_derived(result, fields)
            logger.info(
                "按方案终点调整 eCRF 字段：新增 %d 个、删除通用占位 %d 个",
                len(added), removed,
            )
        return result

    # ------------------------------------------------------------------
    @staticmethod
    def _to_raw_field(entry: Dict[str, Any]) -> Dict[str, Any]:
        """把数据字典条目还原为字段定义（domain 键名不同，需归一化）"""
        raw: Dict[str, Any] = {
            "field_name": entry.get("field_name", ""),
            "field_type": entry.get("field_type", "text"),
            "description": entry.get("description", ""),
            "required": bool(entry.get("required", False)),
            "domain": entry.get("domain") or entry.get("cdash_domain") or "CUSTOM",
        }
        for k in ("unit", "min", "max", "options", "codelist", "codelist_values"):
            if entry.get(k) is not None:
                raw[k] = entry[k]
        return raw

    def _refresh_derived(
        self, result: Dict[str, Any], entries: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """字段集合变化后，同步刷新 schema / 数据字典 / 分组 / 计数"""
        raw = [self._to_raw_field(e) for e in entries]
        result["data_dictionary"] = self._build_dictionary(raw)
        result["form_schema"] = self._build_schema(
            result.get("study_title") or "eCRF", raw,
        )
        result["form_groups"] = self._group_fields(raw)
        result["field_count"] = len(raw)
        result["required_count"] = sum(1 for f in raw if f.get("required"))
        return result

    # ------------------------------------------------------------------
    # 规则引擎生成 (无 LLM 时的自动生成)
    # ------------------------------------------------------------------
    def _rule_generate(
        self,
        study_title: str,
        research_idea: str,
        specialty: str,
        study_type: str,
        visit_schedule: Optional[List[Dict[str, Any]]],
        baseline: Optional[Dict[str, Any]] = None,
        sample_size_result: Optional[Dict[str, Any]] = None,
        disease_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """根据研究类型和学科自动生成 eCRF 字段"""
        if not study_title:
            study_title = research_idea[:60] + "..." if len(research_idea) > 60 else research_idea or "未命名临床研究"

        baseline = baseline or {}
        sample_size_result = sample_size_result or {}
        # 受试者年龄范围必须由方案入排标准推导：沿用成人默认值会让
        # 儿科等特殊人群的真实数据被表单判为越界而无法录入。
        age_range = self._infer_age_range(baseline)

        # 专科判定：专业领域输入框的显式选择优先，未指定时由研究想法/标题
        # 推断。这是让「研究想法不同 → 生成字段不同」的关键——此前字段只由
        # 专业领域决定，而该框默认恒为「内科」，故所有生成结果都一模一样。
        idea_text = f"{research_idea or ''} {study_title or ''}".strip()
        specialty_key = self._infer_specialty_key(specialty, idea_text)
        # 病种层：在专科之上识别更细的病种（如非小细胞肺癌），叠加病种模块字段。
        # 病种自带父专科，可在专科未推断出时回补，保证字段口径一致。
        disease_layer = compose_disease_layer(disease_id, idea_text, specialty_key)
        if not specialty_key and disease_layer.get("specialty_key"):
            specialty_key = disease_layer["specialty_key"]
        display_specialty = self._display_specialty(specialty, specialty_key)

        fields: List[Dict[str, Any]] = []

        # 1. 人口学信息域 (DM) - 所有研究通用
        fields.extend(self._demographic_fields(age_range))

        # 2. 入排标准核查域 (IE) - 由方案入选/排除标准逐条派生
        fields.extend(self._eligibility_fields(baseline))

        # 3. 入组/随机化域 - 根据研究类型
        fields.extend(self._enrollment_fields(study_type))

        # 4. 生命体征与体格测量域 (VS/SC) - 体格范围随人群变化
        fields.extend(self._vital_signs_fields(age_range))

        # 5. 实验室检查域 (LB) - 根据专科定制
        fields.extend(self._lab_fields(specialty_key))

        # 6. 专科评价指标 - 按专科键与研究想法中的适应症组合挑选
        fields.extend(self._specialty_fields(specialty_key, idea_text))

        # 6.5 病种专属模块字段 - 病种识别命中时叠加；
        #     与专科/适应症字段重名时由后续 _dedup_fields 保留首次出现。
        fields.extend(disease_layer["fields"])

        # 7. 试验用药域 (EX) - RCT 需要
        if self._study_type_key(study_type) == "RCT":
            fields.extend(self._treatment_fields())

        # 8. 疗效评价域 (EFFICACY) - 根据研究类型
        fields.extend(self._efficacy_fields(study_type, specialty))

        # 9. 安全性域 (AE) - 所有研究通用
        fields.extend(self._safety_fields())

        # 10. 合并用药域 (CM) - 所有研究通用
        fields.extend(self._concomitant_med_fields())

        # 11. 依从性域 (COMP)
        if self._study_type_key(study_type) == "RCT":
            fields.extend(self._compliance_fields())

        # 12. 研究结束域
        fields.extend(self._study_completion_fields())

        # 适应症组合字段可能与专科/实验室域重名，按字段名去重（保留首次出现），
        # 否则数据字典会出现两条同名定义、表单渲染冲突。
        fields = self._dedup_fields(fields)

        # 生成访视计划：随访时长由方案的随访安排决定，而非固定模板
        visits = visit_schedule or self._generate_visit_schedule(study_type, baseline.get("follow_up"))

        # 构建 JSON Schema 和数据字典
        form_schema = self._build_schema(study_title, fields)
        data_dictionary = self._build_dictionary(fields)
        form_groups = self._group_fields(fields)

        return {
            "study_title": study_title,
            "study_type": study_type,
            "specialty": display_specialty,
            "specialty_key": specialty_key,
            # 病种适配元数据：识别到的病种、置信度、采用的模块、术语与编辑核查
            "disease_id": disease_layer["disease_id"],
            "disease_name": disease_layer["disease_name"],
            "disease_confidence": disease_layer["confidence"],
            "disease_matched_alias": disease_layer["matched_alias"],
            "disease_modules": disease_layer["modules"],
            "terminology_codelists": disease_layer["codelists"],
            "edit_checks": disease_layer["edit_checks"],
            "form_schema": form_schema,
            "data_dictionary": data_dictionary,
            "form_groups": form_groups,
            "visit_schedule": visits,
            "cdisc_compliant": True,
            "field_count": len(fields),
            "required_count": sum(1 for f in fields if f.get("required")),
            "visit_count": len(visits),
            "generation_method": "rule_engine",
            "message": (
                f"已根据 {study_type} 研究设计自动生成 eCRF"
                + (f"（识别病种：{disease_layer['disease_name']}）" if disease_layer["disease_id"] else "")
                + f"，包含 {len(fields)} 个字段、{len(visits)} 个访视时点，符合 CDISC CDASH 规范"
            ),
        }

    @staticmethod
    def _dedup_fields(fields: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """按 field_name 去重，保留首次出现的定义"""
        seen: set = set()
        out: List[Dict[str, Any]] = []
        for f in fields:
            name = str(f.get("field_name", ""))
            if name in seen:
                continue
            seen.add(name)
            out.append(f)
        return out

    # ------------------------------------------------------------------
    # 方案信息推导
    # ------------------------------------------------------------------
    def _infer_age_range(self, baseline: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """从方案入排标准 / 研究人群推导受试者年龄范围

        推导不出时返回空字典，由字段生成器留空并标注；
        绝不回落到 18-90 的成人默认值，否则儿科等特殊人群的
        真实数据会被表单校验判为越界而无法录入。
        """
        baseline = baseline or {}
        texts: List[str] = []
        for key in ("inclusion_criteria", "exclusion_criteria"):
            val = baseline.get(key)
            if isinstance(val, (list, tuple)):
                texts.extend(str(x) for x in val)
            elif val:
                texts.append(str(val))
        for key in ("population", "study_population"):
            if baseline.get(key):
                texts.append(str(baseline[key]))
        blob = " ".join(texts)
        if not blob.strip():
            return {}

        low: Optional[int] = None
        high: Optional[int] = None
        parts: List[str] = []

        m = re.search(r"(\d{1,3})\s*(?:-|~|～|—|–|至|到)\s*(\d{1,3})\s*(?:周)?岁", blob)
        if m:
            low, high = int(m.group(1)), int(m.group(2))
            parts.append(m.group(0))
        else:
            ge = re.search(r"(?:≥|>=|大于等于|不小于|不低于|满)\s*(\d{1,3})\s*(?:周)?岁", blob)
            gt = re.search(r"(?:>|大于|超过)\s*(\d{1,3})\s*(?:周)?岁", blob)
            le = re.search(r"(?:≤|<=|小于等于|不大于|不超过)\s*(\d{1,3})\s*(?:周)?岁", blob)
            lt = re.search(r"(?:<|小于|不足)\s*(\d{1,3})\s*(?:周)?岁", blob)
            if ge:
                low = int(ge.group(1))
                parts.append(ge.group(0))
            elif gt:
                low = int(gt.group(1)) + 1
                parts.append(gt.group(0))
            if le:
                high = int(le.group(1))
                parts.append(le.group(0))
            elif lt:
                high = int(lt.group(1)) - 1
                parts.append(lt.group(0))

        if low is None and high is None:
            return {}
        if low is not None and high is not None and low > high:
            low, high = high, low

        result: Dict[str, Any] = {"source": "；".join(parts)}
        if low is not None:
            result["min"] = low
        if high is not None:
            result["max"] = high
        return result

    @staticmethod
    def _eligibility_fields(baseline: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """入排标准核查域 (IE) - 由方案的入选/排除标准逐条派生

        方案写了标准而 eCRF 不采集核查项，筛选期是否合规就无从溯源；
        因此每一条标准生成一个独立的核查字段，条目数与方案条目一一对应。
        方案未给出标准时不凭空生成，返回空列表。
        """
        baseline = baseline or {}

        def _items(key: str) -> List[str]:
            val = baseline.get(key)
            if isinstance(val, (list, tuple)):
                return [str(x).strip() for x in val if str(x).strip()]
            if val:
                return [line.strip(" -•\t") for line in str(val).splitlines() if line.strip(" -•\t")]
            return []

        fields: List[Dict[str, Any]] = []
        for label, key, options in (
            ("入选标准", "inclusion_criteria", ["符合", "不符合"]),
            ("排除标准", "exclusion_criteria", ["不存在", "存在"]),
        ):
            for idx, text in enumerate(_items(key), 1):
                fields.append({
                    "field_name": f"{label}{idx}核查",
                    "field_type": "select",
                    "description": text,
                    "required": True,
                    "options": options,
                    "domain": "IE",
                })
        return fields

    # ------------------------------------------------------------------
    # 字段生成器 - 各域
    # ------------------------------------------------------------------
    def _demographic_fields(self, age_range: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """人口学信息 (DM 域)"""
        age_range = age_range or {}
        age_field: Dict[str, Any] = {
            "field_name": "年龄", "field_type": "integer", "required": True,
            "unit": "岁", "domain": "DM",
        }
        if "min" in age_range or "max" in age_range:
            if "min" in age_range:
                age_field["min"] = age_range["min"]
            if "max" in age_range:
                age_field["max"] = age_range["max"]
            age_field["description"] = f"岁（依据方案入排标准：{age_range.get('source') or ''}）"
        else:
            # 方案未给出年龄范围时留空并标注，不写入成人默认值
            age_field["description"] = "岁（方案未明确年龄范围，录入范围【需提供】按入排标准补充）"
        return [
            {"field_name": "受试者编号", "field_type": "text", "description": "唯一受试者标识符", "required": True, "domain": "DM"},
            {"field_name": "姓名缩写", "field_type": "text", "description": "受试者姓名首字母缩写（保护隐私）", "required": True, "domain": "DM"},
            age_field,
            {"field_name": "性别", "field_type": "select", "description": "生物学性别", "required": True, "options": ["男", "女"], "domain": "DM"},
            {"field_name": "民族", "field_type": "select", "description": "民族", "options": ["汉族", "回族", "满族", "蒙古族", "藏族", "维吾尔族", "其他"], "domain": "DM"},
            {"field_name": "受教育程度", "field_type": "select", "description": "最高学历", "options": ["小学及以下", "初中", "高中/中专", "大专", "本科", "硕士及以上"], "domain": "DM"},
            {"field_name": "婚姻状况", "field_type": "select", "description": "婚姻状态", "options": ["未婚", "已婚", "离异", "丧偶"], "domain": "DM"},
            {"field_name": "职业", "field_type": "text", "description": "当前职业", "domain": "DM"},
        ]

    def _enrollment_fields(self, study_type: str) -> List[Dict[str, Any]]:
        """入组/随机化信息"""
        fields = [
            {"field_name": "签署知情同意日期", "field_type": "date", "description": "受试者签署知情同意书日期", "required": True, "domain": "DM"},
            {"field_name": "入组日期", "field_type": "date", "description": "受试者正式入组日期", "required": True, "domain": "DM"},
        ]
        if self._study_type_key(study_type) == "RCT":
            fields.extend([
                {"field_name": "随机化日期", "field_type": "date", "description": "随机化分配日期", "required": True, "domain": "DM"},
                {"field_name": "随机化分组", "field_type": "select", "description": "随机化分配结果", "required": True, "options": ["试验组", "对照组"], "domain": "DM"},
                {"field_name": "随机化方法", "field_type": "select", "description": "随机化方法", "options": ["简单随机", "区组随机", "分层随机", "分层区组随机"], "domain": "DM"},
            ])
        return fields

    def _vital_signs_fields(self, age_range: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
        """生命体征 (VS 域)

        身高/体重/BMI/腰围与血压的正常录入范围随人群年龄变化：
        儿童身高远低于 140cm、体重远低于 35kg，沿用成人范围会把
        真实测量值判为越界。年龄无法推导时不硬编码成人范围，留空并标注。
        """
        age_range = age_range or {}
        age_max = age_range.get("max")
        age_min = age_range.get("min")
        note = f"（依据方案人群：{age_range.get('source') or ''}）" if age_range.get("source") else ""

        def _sc(name: str, desc: str, unit: str, adult: tuple, child: tuple, required: bool = False) -> Dict[str, Any]:
            f: Dict[str, Any] = {
                "field_name": name, "field_type": "number", "unit": unit, "domain": "SC",
                "description": desc,
            }
            if required:
                f["required"] = True
            if age_min is None and age_max is None:
                f["description"] = f"{desc}（方案未明确人群年龄，录入范围【需提供】按目标人群补充）"
                return f
            lo, hi = child if (age_max is not None and age_max < 18) else adult
            f["min"], f["max"] = lo, hi
            f["description"] = f"{desc}{note}"
            return f

        fields: List[Dict[str, Any]] = [
            _sc("身高", "身高", "cm", (140, 200), (40, 190)),
            _sc("体重", "体重", "kg", (35, 120), (2, 100), required=True),
            _sc("BMI", "体质指数 (自动计算)", "kg/m²", (15, 40), (8, 40)),
            _sc("腰围", "腰围", "cm", (50, 150), (30, 150)),
        ]

        pediatric = age_max is not None and age_max < 18
        bp_note = note or ""
        fields.extend([
            {"field_name": "收缩压", "field_type": "integer", "description": f"收缩压{bp_note}",
             "min": 50 if pediatric else 80, "max": 200 if pediatric else 250,
             "unit": "mmHg", "required": True, "domain": "VS"},
            {"field_name": "舒张压", "field_type": "integer", "description": f"舒张压{bp_note}",
             "min": 25 if pediatric else 40, "max": 130 if pediatric else 150,
             "unit": "mmHg", "required": True, "domain": "VS"},
            {"field_name": "心率", "field_type": "integer", "description": f"心率{bp_note}",
             "min": 40 if pediatric else 30, "max": 220, "unit": "bpm", "required": True, "domain": "VS"},
            {"field_name": "呼吸频率", "field_type": "integer", "description": f"呼吸频率{bp_note}",
             "min": 8, "max": 80 if pediatric else 40, "unit": "次/分", "domain": "VS"},
            {"field_name": "体温", "field_type": "number", "description": "体温", "min": 35, "max": 42, "unit": "℃", "domain": "VS"},
            {"field_name": "血氧饱和度", "field_type": "integer", "description": "经皮血氧饱和度", "min": 70, "max": 100, "unit": "%", "domain": "VS"},
        ])
        return fields

    def _lab_fields(self, specialty_key: Optional[str]) -> List[Dict[str, Any]]:
        """实验室检查 (LB 域) - 根据专科键定制"""
        # 通用实验室检查
        fields = [
            {"field_name": "血红蛋白", "field_type": "number", "description": "血红蛋白", "min": 50, "max": 250, "unit": "g/L", "required": True, "domain": "LB"},
            {"field_name": "白细胞计数", "field_type": "number", "description": "白细胞计数", "min": 0.5, "max": 50, "unit": "×10⁹/L", "required": True, "domain": "LB"},
            {"field_name": "血小板计数", "field_type": "number", "description": "血小板计数", "min": 20, "max": 800, "unit": "×10⁹/L", "required": True, "domain": "LB"},
            {"field_name": "中性粒细胞", "field_type": "number", "description": "中性粒细胞计数", "min": 0.5, "max": 40, "unit": "×10⁹/L", "domain": "LB"},
            {"field_name": "淋巴细胞", "field_type": "number", "description": "淋巴细胞计数", "min": 0.5, "max": 10, "unit": "×10⁹/L", "domain": "LB"},
            {"field_name": "谷丙转氨酶", "field_type": "number", "description": "ALT", "min": 0, "max": 1000, "unit": "U/L", "required": True, "domain": "LB"},
            {"field_name": "谷草转氨酶", "field_type": "number", "description": "AST", "min": 0, "max": 1000, "unit": "U/L", "required": True, "domain": "LB"},
            {"field_name": "总胆红素", "field_type": "number", "description": "总胆红素", "min": 0, "max": 200, "unit": "μmol/L", "domain": "LB"},
            {"field_name": "肌酐", "field_type": "number", "description": "血清肌酐", "min": 20, "max": 1500, "unit": "μmol/L", "required": True, "domain": "LB"},
            {"field_name": "尿素氮", "field_type": "number", "description": "BUN", "min": 1, "max": 50, "unit": "mmol/L", "domain": "LB"},
            {"field_name": "eGFR", "field_type": "number", "description": "估算肾小球滤过率", "min": 5, "max": 200, "unit": "mL/min/1.73m²", "domain": "LB"},
        ]

        # 按专科追加特色检查
        if specialty_key == "CARDIOLOGY":
            fields.extend([
                {"field_name": "总胆固醇", "field_type": "number", "description": "TC", "min": 2, "max": 15, "unit": "mmol/L", "required": True, "domain": "LB"},
                {"field_name": "甘油三酯", "field_type": "number", "description": "TG", "min": 0.3, "max": 10, "unit": "mmol/L", "required": True, "domain": "LB"},
                {"field_name": "低密度脂蛋白", "field_type": "number", "description": "LDL-C", "min": 0.5, "max": 8, "unit": "mmol/L", "required": True, "domain": "LB"},
                {"field_name": "高密度脂蛋白", "field_type": "number", "description": "HDL-C", "min": 0.2, "max": 4, "unit": "mmol/L", "domain": "LB"},
                {"field_name": "肌钙蛋白", "field_type": "number", "description": "cTnI", "min": 0, "max": 100, "unit": "ng/mL", "domain": "LB"},
                {"field_name": "B型利钠肽", "field_type": "number", "description": "BNP", "min": 0, "max": 5000, "unit": "pg/mL", "domain": "LB"},
            ])
        elif specialty_key == "ENDOCRINE":
            fields.extend([
                {"field_name": "空腹血糖", "field_type": "number", "description": "FBG", "min": 2, "max": 30, "unit": "mmol/L", "required": True, "domain": "LB"},
                {"field_name": "糖化血红蛋白", "field_type": "number", "description": "HbA1c", "min": 4, "max": 15, "unit": "%", "required": True, "domain": "LB"},
                {"field_name": "餐后2小时血糖", "field_type": "number", "description": "2h-PBG", "min": 2, "max": 35, "unit": "mmol/L", "domain": "LB"},
                {"field_name": "胰岛素", "field_type": "number", "description": "空腹胰岛素", "min": 1, "max": 100, "unit": "mIU/L", "domain": "LB"},
                {"field_name": "C肽", "field_type": "number", "description": "空腹C肽", "min": 0.5, "max": 10, "unit": "ng/mL", "domain": "LB"},
            ])
        elif specialty_key == "NEPHROLOGY":
            fields.extend([
                {"field_name": "尿蛋白", "field_type": "select", "description": "尿蛋白定性", "options": ["阴性", "微量", "1+", "2+", "3+", "4+"], "required": True, "domain": "LB"},
                {"field_name": "尿微量白蛋白", "field_type": "number", "description": "24h尿微量白蛋白", "min": 0, "max": 5000, "unit": "mg/24h", "required": True, "domain": "LB"},
                {"field_name": "24小时尿蛋白定量", "field_type": "number", "description": "24h尿蛋白", "min": 0, "max": 20, "unit": "g/24h", "domain": "LB"},
                {"field_name": "血尿酸", "field_type": "number", "description": "UA", "min": 90, "max": 800, "unit": "μmol/L", "domain": "LB"},
            ])
        elif specialty_key == "ONCOLOGY":
            fields.extend([
                {"field_name": "CEA", "field_type": "number", "description": "癌胚抗原", "min": 0, "max": 1000, "unit": "ng/mL", "domain": "LB"},
                {"field_name": "CA125", "field_type": "number", "description": "糖类抗原125", "min": 0, "max": 1000, "unit": "U/mL", "domain": "LB"},
                {"field_name": "CA199", "field_type": "number", "description": "糖类抗原199", "min": 0, "max": 1000, "unit": "U/mL", "domain": "LB"},
                {"field_name": "AFP", "field_type": "number", "description": "甲胎蛋白", "min": 0, "max": 1000, "unit": "ng/mL", "domain": "LB"},
            ])
        elif specialty_key == "GASTROENTEROLOGY":
            fields.extend([
                {"field_name": "血淀粉酶", "field_type": "number", "description": "AMY", "min": 0, "max": 1000, "unit": "U/L", "domain": "LB"},
                {"field_name": "便潜血", "field_type": "select", "description": "FOBT", "options": ["阴性", "阳性"], "domain": "LB"},
            ])
        elif specialty_key == "RHEUMATOLOGY":
            fields.extend([
                {"field_name": "类风湿因子", "field_type": "number", "description": "RF", "min": 0, "max": 1000, "unit": "IU/mL", "domain": "LB"},
                {"field_name": "抗CCP抗体", "field_type": "select", "description": "抗环瓜氨酸肽抗体", "options": ["阴性", "阳性"], "domain": "LB"},
                {"field_name": "抗核抗体", "field_type": "select", "description": "ANA", "options": ["阴性", "阳性"], "domain": "LB"},
            ])
        elif specialty_key == "INFECTIOUS":
            fields.extend([
                {"field_name": "乙肝表面抗原", "field_type": "select", "description": "HBsAg", "options": ["阴性", "阳性"], "domain": "LB"},
                {"field_name": "抗HCV抗体", "field_type": "select", "description": "丙肝抗体", "options": ["阴性", "阳性"], "domain": "LB"},
                {"field_name": "降钙素原", "field_type": "number", "description": "PCT", "min": 0, "max": 100, "unit": "ng/mL", "domain": "LB"},
            ])
        elif specialty_key == "HEMATOLOGY":
            fields.extend([
                {"field_name": "网织红细胞计数", "field_type": "number", "description": "RET", "min": 0, "max": 20, "unit": "%", "domain": "LB"},
                {"field_name": "铁蛋白", "field_type": "number", "description": "Ferritin", "min": 0, "max": 2000, "unit": "ng/mL", "domain": "LB"},
                {"field_name": "叶酸", "field_type": "number", "description": "血清叶酸", "min": 0, "max": 50, "unit": "ng/mL", "domain": "LB"},
            ])

        fields.append({"field_name": "C反应蛋白", "field_type": "number", "description": "CRP", "min": 0, "max": 500, "unit": "mg/L", "domain": "LB"})
        fields.append({"field_name": "血沉", "field_type": "number", "description": "ESR", "min": 0, "max": 150, "unit": "mm/h", "domain": "LB"})
        return fields

    def _specialty_fields(self, specialty_key: Optional[str], idea_text: str = "") -> List[Dict[str, Any]]:
        """学科专科评价指标

        专科分支由 ``specialty_key`` 决定（专业领域输入框或研究想法推断），
        ``idea_text`` 再按适应症关键词补充组合指标，使「研究想法不同 →
        字段不同」。两者都拿不到专科时回落通用占位疗效字段。
        """
        key = specialty_key
        if key == "CARDIOLOGY":
            fields = [
                {"field_name": "NYHA分级", "field_type": "select", "description": "心功能分级", "options": ["Ⅰ级", "Ⅱ级", "Ⅲ级", "Ⅳ级"], "required": True, "domain": "EFFICACY"},
                {"field_name": "Killip分级", "field_type": "select", "description": "Killip分级", "options": ["Ⅰ级", "Ⅱ级", "Ⅲ级", "Ⅳ级"], "domain": "EFFICACY"},
                {"field_name": "左室射血分数", "field_type": "number", "description": "LVEF (超声心动图)", "min": 10, "max": 80, "unit": "%", "required": True, "domain": "EFFICACY"},
                {"field_name": "左室舒张末内径", "field_type": "number", "description": "LVEDD", "min": 30, "max": 80, "unit": "mm", "domain": "EFFICACY"},
                {"field_name": "6分钟步行距离", "field_type": "number", "description": "6MWT", "min": 0, "max": 800, "unit": "m", "domain": "EFFICACY"},
            ]
        elif key == "ENDOCRINE":
            fields = [
                {"field_name": "HbA1c达标率", "field_type": "select", "description": "HbA1c是否达标(<7%)", "options": ["达标", "未达标"], "required": True, "domain": "EFFICACY"},
                {"field_name": "空腹血糖变化值", "field_type": "number", "description": "FBG较基线变化", "unit": "mmol/L", "domain": "EFFICACY"},
                {"field_name": "胰岛素日剂量", "field_type": "number", "description": "每日胰岛素总量", "min": 0, "max": 200, "unit": "IU/d", "domain": "EFFICACY"},
                {"field_name": "低血糖事件次数", "field_type": "integer", "description": "低血糖发生次数", "min": 0, "max": 100, "unit": "次", "domain": "EFFICACY"},
            ]
        elif key == "NEPHROLOGY":
            fields = [
                {"field_name": "eGFR变化值", "field_type": "number", "description": "eGFR较基线变化", "unit": "mL/min/1.73m²", "required": True, "domain": "EFFICACY"},
                {"field_name": "尿蛋白转归", "field_type": "select", "description": "尿蛋白变化", "options": ["完全缓解", "部分缓解", "无效", "恶化"], "required": True, "domain": "EFFICACY"},
                {"field_name": "血肌酐翻倍", "field_type": "select", "description": "血肌酐是否翻倍", "options": ["是", "否"], "domain": "EFFICACY"},
                {"field_name": "终末期肾病", "field_type": "select", "description": "是否进展为ESRD", "options": ["是", "否"], "domain": "EFFICACY"},
            ]
        elif key == "ONCOLOGY":
            fields = [
                {"field_name": "客观缓解率", "field_type": "select", "description": "ORR (RECIST 1.1)", "options": ["完全缓解(CR)", "部分缓解(PR)", "疾病稳定(SD)", "疾病进展(PD)"], "required": True, "domain": "EFFICACY"},
                {"field_name": "无进展生存期", "field_type": "number", "description": "PFS", "unit": "月", "domain": "EFFICACY"},
                {"field_name": "总生存期", "field_type": "number", "description": "OS", "unit": "月", "domain": "EFFICACY"},
                {"field_name": "生活质量评分", "field_type": "integer", "description": "EORTC QLQ-C30", "min": 0, "max": 100, "domain": "EFFICACY"},
            ]
        elif key == "NEUROLOGY":
            fields = [
                {"field_name": "NIHSS评分", "field_type": "integer", "description": "NIH卒中量表", "min": 0, "max": 42, "required": True, "domain": "EFFICACY"},
                {"field_name": "mRS评分", "field_type": "integer", "description": "改良Rankin量表", "min": 0, "max": 6, "required": True, "domain": "EFFICACY"},
                {"field_name": "GCS评分", "field_type": "integer", "description": "格拉斯哥昏迷量表", "min": 3, "max": 15, "domain": "EFFICACY"},
                {"field_name": "MMSE评分", "field_type": "integer", "description": "简易精神状态检查", "min": 0, "max": 30, "domain": "EFFICACY"},
            ]
        elif key == "RESPIRATORY":
            fields = [
                {"field_name": "FEV1", "field_type": "number", "description": "第一秒用力呼气容积", "min": 0, "max": 5, "unit": "L", "required": True, "domain": "EFFICACY"},
                {"field_name": "FEV1/FVC", "field_type": "number", "description": "FEV1/FVC比值", "min": 20, "max": 100, "unit": "%", "domain": "EFFICACY"},
                {"field_name": "CAT评分", "field_type": "integer", "description": "COPD评估测试", "min": 0, "max": 40, "domain": "EFFICACY"},
                {"field_name": "mMRC分级", "field_type": "select", "description": "呼吸困难分级", "options": ["0级", "1级", "2级", "3级", "4级"], "domain": "EFFICACY"},
            ]
        elif key == "GASTROENTEROLOGY":
            fields = [
                {"field_name": "内镜下黏膜愈合", "field_type": "select", "description": "内镜下黏膜愈合情况", "options": ["愈合", "部分愈合", "未愈合"], "required": True, "domain": "EFFICACY"},
                {"field_name": "Mayo评分", "field_type": "integer", "description": "溃疡性结肠炎Mayo评分", "min": 0, "max": 12, "domain": "EFFICACY"},
                {"field_name": "Child-Pugh分级", "field_type": "select", "description": "肝硬化肝功能分级", "options": ["A级", "B级", "C级"], "domain": "EFFICACY"},
                {"field_name": "腹部症状缓解", "field_type": "select", "description": "腹部症状缓解情况", "options": ["完全缓解", "部分缓解", "无缓解"], "domain": "EFFICACY"},
            ]
        elif key == "DERMATOLOGY":
            fields = [
                {"field_name": "PASI评分", "field_type": "number", "description": "银屑病面积与严重程度指数", "min": 0, "max": 72, "required": True, "domain": "EFFICACY"},
                {"field_name": "PASI 75应答", "field_type": "select", "description": "PASI较基线改善≥75%", "options": ["是", "否"], "required": True, "domain": "EFFICACY"},
                {"field_name": "皮损面积(BSA)", "field_type": "number", "description": "体表受累面积百分比", "min": 0, "max": 100, "unit": "%", "domain": "EFFICACY"},
                {"field_name": "DLQI评分", "field_type": "integer", "description": "皮肤病生活质量指数", "min": 0, "max": 30, "domain": "EFFICACY"},
                {"field_name": "瘙痒NRS评分", "field_type": "integer", "description": "瘙痒数字评分量表", "min": 0, "max": 10, "domain": "EFFICACY"},
            ]
        elif key == "RHEUMATOLOGY":
            fields = [
                {"field_name": "DAS28评分", "field_type": "number", "description": "28关节疾病活动评分", "min": 0, "max": 10, "required": True, "domain": "EFFICACY"},
                {"field_name": "ACR20应答", "field_type": "select", "description": "ACR20改善标准", "options": ["达标", "未达标"], "required": True, "domain": "EFFICACY"},
                {"field_name": "关节肿胀数", "field_type": "integer", "description": "28关节中肿胀关节数", "min": 0, "max": 28, "domain": "EFFICACY"},
                {"field_name": "关节压痛数", "field_type": "integer", "description": "28关节中压痛关节数", "min": 0, "max": 28, "domain": "EFFICACY"},
                {"field_name": "晨僵时间", "field_type": "number", "description": "晨僵持续时间", "min": 0, "max": 1440, "unit": "min", "domain": "EFFICACY"},
            ]
        elif key == "PSYCHIATRY":
            fields = [
                {"field_name": "HAMD-17评分", "field_type": "integer", "description": "汉密尔顿抑郁量表17项", "min": 0, "max": 52, "required": True, "domain": "EFFICACY"},
                {"field_name": "HAMA评分", "field_type": "integer", "description": "汉密尔顿焦虑量表", "min": 0, "max": 56, "domain": "EFFICACY"},
                {"field_name": "PHQ-9评分", "field_type": "integer", "description": "患者健康问卷抑郁量表", "min": 0, "max": 27, "domain": "EFFICACY"},
                {"field_name": "CGI-S评分", "field_type": "integer", "description": "临床总体印象-严重程度", "min": 1, "max": 7, "domain": "EFFICACY"},
            ]
        elif key == "INFECTIOUS":
            fields = [
                {"field_name": "病原学转阴", "field_type": "select", "description": "病原学检测是否转阴", "options": ["是", "否", "不适用"], "required": True, "domain": "EFFICACY"},
                {"field_name": "病毒载量", "field_type": "number", "description": "病毒核酸载量(log10)", "min": 0, "max": 12, "unit": "log10 IU/mL", "domain": "EFFICACY"},
                {"field_name": "体温恢复正常时间", "field_type": "number", "description": "体温恢复正常所需天数", "min": 0, "max": 60, "unit": "天", "domain": "EFFICACY"},
                {"field_name": "临床治愈", "field_type": "select", "description": "是否达到临床治愈", "options": ["是", "否"], "domain": "EFFICACY"},
            ]
        elif key == "HEMATOLOGY":
            fields = [
                {"field_name": "血红蛋白变化值", "field_type": "number", "description": "血红蛋白较基线变化", "unit": "g/L", "required": True, "domain": "EFFICACY"},
                {"field_name": "输血次数", "field_type": "integer", "description": "研究期间输血次数", "min": 0, "max": 100, "domain": "EFFICACY"},
                {"field_name": "血液学缓解", "field_type": "select", "description": "血液学缓解状态", "options": ["完全缓解", "部分缓解", "未缓解"], "domain": "EFFICACY"},
            ]
        elif key == "OPHTHALMOLOGY":
            fields = [
                {"field_name": "最佳矫正视力(BCVA)", "field_type": "number", "description": "ETDRS字母数", "min": 0, "max": 100, "required": True, "domain": "EFFICACY"},
                {"field_name": "眼压", "field_type": "number", "description": "Goldmann眼压", "min": 0, "max": 60, "unit": "mmHg", "domain": "EFFICACY"},
                {"field_name": "中央视网膜厚度", "field_type": "number", "description": "OCT中央视网膜厚度", "min": 0, "max": 1200, "unit": "μm", "domain": "EFFICACY"},
            ]
        elif key == "ORTHOPEDICS":
            fields = [
                {"field_name": "骨密度T值", "field_type": "number", "description": "腰椎骨密度T值", "min": -6, "max": 4, "required": True, "domain": "EFFICACY"},
                {"field_name": "WOMAC评分", "field_type": "integer", "description": "骨关节炎指数", "min": 0, "max": 96, "domain": "EFFICACY"},
                {"field_name": "VAS疼痛评分", "field_type": "integer", "description": "疼痛视觉模拟评分", "min": 0, "max": 10, "domain": "EFFICACY"},
            ]
        else:
            # 通用疗效评价占位。方案一旦给出真实终点，
            # _ensure_endpoint_fields 会按 _PLACEHOLDER_ENDPOINT_FIELDS 把
            # 「主要疗效终点」「次要疗效终点」删除，避免两套疗效采集项并存。
            fields = [
                {"field_name": "主要疗效终点", "field_type": "select", "description": "主要疗效终点评价", "options": ["显效", "有效", "无效", "恶化"], "required": True, "domain": "EFFICACY"},
                {"field_name": "次要疗效终点", "field_type": "select", "description": "次要疗效终点评价", "options": ["显效", "有效", "无效", "恶化"], "domain": "EFFICACY"},
                {"field_name": "症状改善评分", "field_type": "integer", "description": "VAS视觉模拟评分", "min": 0, "max": 10, "required": True, "domain": "EFFICACY"},
                {"field_name": "生活质量评分", "field_type": "integer", "description": "生活质量量表评分", "min": 0, "max": 100, "domain": "EFFICACY"},
            ]

        return self._augment_indication_fields(fields, idea_text)

    @staticmethod
    def _augment_indication_fields(
        fields: List[Dict[str, Any]], idea_text: str,
    ) -> List[Dict[str, Any]]:
        """按研究想法中的适应症关键词补充组合字段（按字段名去重）。

        专业领域只给出一个专科，而研究想法可能同时涉及多个适应症；
        这里追加适应症专属疗效指标，使字段组合随想法变化。
        """
        low = (idea_text or "").lower()
        if not low:
            return fields
        existing = {str(f.get("field_name", "")) for f in fields}
        for keywords, extra in _INDICATION_FIELDS:
            if not any(k in low for k in keywords):
                continue
            for f in extra:
                name = f["field_name"]
                if name in existing:
                    continue
                existing.add(name)
                fields.append(dict(f))
        return fields

    @classmethod
    def _match_specialty_key(cls, text: Optional[str]) -> Optional[str]:
        """按关键词在文本中的首次出现位置匹配专科键；无命中返回 None。"""
        low = (text or "").lower()
        if not low.strip():
            return None
        best_key: Optional[str] = None
        best_pos: Optional[int] = None
        for key_name, words in _SPECIALTY_KEYWORDS.items():
            for w in words:
                pos = low.find(w)
                if pos < 0:
                    continue
                if best_pos is None or pos < best_pos:
                    best_pos, best_key = pos, key_name
        return best_key

    @classmethod
    def _infer_specialty_key(
        cls, specialty: Optional[str], idea_text: Optional[str] = None,
    ) -> Optional[str]:
        """推断专科键：专业领域输入框优先，未命中再由研究想法/标题推断。"""
        return cls._match_specialty_key(specialty) or cls._match_specialty_key(idea_text)

    @classmethod
    def _display_specialty(cls, specialty: Optional[str], key: Optional[str]) -> str:
        """专业领域为通用值时，用推断出的专科名替换展示。"""
        name = (specialty or "").strip()
        if key and name in _GENERIC_SPECIALTIES:
            return _SPECIALTY_DISPLAY.get(key, name or specialty or "内科")
        return name or (specialty or "内科")

    @classmethod
    def _extract_secondary_endpoints(cls, text: Optional[str]) -> List[str]:
        """从研究想法/标题中抽取明示的次要终点列表；读不到返回空列表。

        仅在「次要终点为/是/：…」等明示句式下取值，并在其后首个其他方案
        要素（主要终点、样本量…）或句末处截断，避免误吞后续内容。
        不做任何推理或补全——抠错终点比留空危害更大。
        """
        src = (text or "").strip()
        if not src:
            return []
        # 抹平空白与换行，使 `.+` 不被行边界截断
        flat = re.sub(r"\s+", "", src)
        segment = ""
        for pat in _SECONDARY_EP_PATTERNS:
            m = re.search(pat, flat)
            if m:
                segment = m.group(1)
                break
        if not segment:
            return []
        # 在首个后续要素关键词处截断
        cut = len(segment)
        for stop in _SECONDARY_EP_STOPS:
            pos = segment.find(stop)
            if pos >= 0:
                cut = min(cut, pos)
        segment = segment[:cut]
        out: List[str] = []
        for part in _SECONDARY_EP_SPLIT.split(segment):
            name = part.strip("：:。.；;，,、 ")
            if name and name not in out:
                out.append(name)
        return out

    def _treatment_fields(self) -> List[Dict[str, Any]]:
        """试验用药 (EX 域)"""
        return [
            {"field_name": "试验药物名称", "field_type": "text", "description": "随机化分配的试验药物", "required": True, "domain": "EX"},
            {"field_name": "给药剂量", "field_type": "number", "description": "每次给药剂量", "min": 0, "max": 1000, "required": True, "domain": "EX"},
            {"field_name": "给药频率", "field_type": "select", "description": "给药频次", "options": ["每日一次(QD)", "每日两次(BID)", "每日三次(TID)", "每周一次", "每两周一次", "每月一次"], "required": True, "domain": "EX"},
            {"field_name": "给药途径", "field_type": "select", "description": "给药途径", "options": ["口服", "静脉注射", "静脉滴注", "肌肉注射", "皮下注射", "吸入", "外用"], "required": True, "domain": "EX"},
            {"field_name": "首次给药日期", "field_type": "date", "description": "首次给药日期", "required": True, "domain": "EX"},
        ]

    def _efficacy_fields(self, study_type: str, specialty: str) -> List[Dict[str, Any]]:
        """疗效评价 (EFFICACY 域)"""
        # 已在 _specialty_fields 中按学科生成，这里补充通用字段
        return [
            {"field_name": "疗效评价日期", "field_type": "date", "description": "本次疗效评价日期", "required": True, "domain": "EFFICACY"},
            {"field_name": "评价者", "field_type": "text", "description": "疗效评价者姓名", "domain": "EFFICACY"},
        ]

    def _safety_fields(self) -> List[Dict[str, Any]]:
        """安全性评价 (AE 域)"""
        return [
            {"field_name": "不良事件发生", "field_type": "select", "description": "本次访视期间是否发生不良事件", "options": ["是", "否"], "required": True, "domain": "AE"},
            {"field_name": "不良事件名称", "field_type": "text", "description": "不良事件诊断/症状描述", "domain": "AE"},
            {"field_name": "不良事件开始日期", "field_type": "date", "description": "AE开始日期", "domain": "AE"},
            {"field_name": "不良事件结束日期", "field_type": "date", "description": "AE结束日期（如持续则填'持续'）", "domain": "AE"},
            {"field_name": "不良事件严重程度", "field_type": "select", "description": "AE严重程度分级 (CTCAE)", "options": ["1级(轻度)", "2级(中度)", "3级(重度)", "4级(危及生命)", "5级(死亡)"], "domain": "AE"},
            {"field_name": "不良事件与试验药物关系", "field_type": "select", "description": "因果关系评估", "options": ["肯定有关", "很可能有关", "可能有关", "可能无关", "肯定无关"], "domain": "AE"},
            {"field_name": "严重不良事件", "field_type": "select", "description": "是否为严重不良事件(SAE)", "options": ["是", "否"], "domain": "AE"},
            {"field_name": "不良事件转归", "field_type": "select", "description": "AE结局", "options": ["痊愈", "好转", "未变化", "加重", "死亡"], "domain": "AE"},
            {"field_name": "不良事件处理", "field_type": "select", "description": "对AE采取的措施", "options": ["未处理", "调整剂量", "暂停用药", "永久停药", "对症治疗"], "domain": "AE"},
        ]

    def _concomitant_med_fields(self) -> List[Dict[str, Any]]:
        """合并用药 (CM 域)"""
        return [
            {"field_name": "合并用药发生", "field_type": "select", "description": "本次访视期间是否使用合并用药", "options": ["是", "否"], "required": True, "domain": "CM"},
            {"field_name": "合并用药名称", "field_type": "text", "description": "合并用药通用名", "domain": "CM"},
            {"field_name": "合并用药适应症", "field_type": "text", "description": "用药适应症", "domain": "CM"},
            {"field_name": "合并用药剂量", "field_type": "text", "description": "剂量+单位", "domain": "CM"},
            {"field_name": "合并用药频率", "field_type": "select", "description": "用药频次", "options": ["QD", "BID", "TID", "QID", "PRN", "QW", "Q2W", "QM"], "domain": "CM"},
            {"field_name": "合并用药开始日期", "field_type": "date", "description": "开始日期", "domain": "CM"},
            {"field_name": "合并用药结束日期", "field_type": "date", "description": "结束日期（持续则留空）", "domain": "CM"},
        ]

    def _compliance_fields(self) -> List[Dict[str, Any]]:
        """依从性评估 (COMP 域)"""
        return [
            {"field_name": "应服药量", "field_type": "integer", "description": "本周期应服用药片数", "min": 0, "max": 1000, "domain": "COMP"},
            {"field_name": "实际服药量", "field_type": "integer", "description": "本周期实际服用药片数", "min": 0, "max": 1000, "domain": "COMP"},
            {"field_name": "药物依从性", "field_type": "number", "description": "依从性百分比 (实际/应服×100%)", "min": 0, "max": 150, "unit": "%", "required": True, "domain": "COMP"},
            {"field_name": "依从性评估", "field_type": "select", "description": "依从性是否合格(≥80%)", "options": ["合格", "不合格"], "domain": "COMP"},
        ]

    def _study_completion_fields(self) -> List[Dict[str, Any]]:
        """研究结束/退出"""
        return [
            {"field_name": "研究完成状态", "field_type": "select", "description": "受试者完成研究情况", "options": ["完成研究", "主动退出", "失访", "因不良事件退出", "因疗效不佳退出", "违反方案退出", "其他"], "required": True, "domain": "DM"},
            {"field_name": "研究终止日期", "field_type": "date", "description": "研究结束/退出日期", "domain": "DM"},
            {"field_name": "退出原因", "field_type": "textarea", "description": "详细退出原因说明", "domain": "DM"},
        ]

    # ------------------------------------------------------------------
    # 访视计划生成
    # ------------------------------------------------------------------
    @staticmethod
    def _study_type_key(study_type: str) -> str:
        """把研究类型归一化为内部 canonical 键。

        调用方（尤其研究设计基线）常传 "interventional" / "干预性" 这类别名，
        早期实现只比对 "RCT/队列/病例对照"，别名会全部落到"横断面调查"兜底分支，
        导致访视计划只有 1 个时点、且访视类型与研究类型冲突。
        此处统一归一化：干预性别名按 RCT 处理，随访结构为筛选-治疗-随访。
        """
        st = (study_type or "").strip().lower()
        if any(k in st for k in (
            "rct", "随机对照", "interventional", "intervention", "干预",
            "experimental", "试验性", "实验性", "优效", "非劣效", "等效",
        )):
            return "RCT"
        if any(k in st for k in ("cohort", "队列")):
            return "COHORT"
        if any(k in st for k in ("case_control", "case-control", "病例对照")):
            return "CASE_CONTROL"
        if any(k in st for k in ("cross_sectional", "cross-sectional", "横断面")):
            return "CROSS_SECTIONAL"
        # 未知类型：沿用调用层的默认语义（与研究类型默认值 RCT 保持一致）
        return "RCT"

    def _generate_visit_schedule(self, study_type: str, follow_up: Optional[str] = None) -> List[Dict[str, Any]]:
        """根据研究类型自动生成访视计划

        随访时长必须来自方案的随访安排：固定 12 周 / 36 月的模板会与
        方案写明的随访期直接矛盾（例如方案随访 6 个月却只排到第 12 周）。
        无法解析时才回落到按研究类型的默认模板。
        """
        months = self._parse_follow_up_months(follow_up)
        _key = self._study_type_key(study_type)
        if _key == "RCT":
            visits = [
                {"visit": "V0", "name": "筛选期", "timing": "Day -14 ~ -1", "type": "screening", "procedures": ["知情同意", "入排标准核查", "人口学信息", "病史采集", "体格检查", "实验室检查", "心电图"]},
                {"visit": "V1", "name": "基线/随机化", "timing": "Day 0", "type": "baseline", "procedures": ["随机化", "基线生命体征", "基线实验室检查", "基线疗效评价", "首次给药"]},
            ]
            if months is None:
                visits.extend([
                    {"visit": "V2", "name": "第1周访视", "timing": "Day 7 ±2", "type": "treatment", "procedures": ["生命体征", "不良事件评估", "依从性评估", "合并用药记录"]},
                    {"visit": "V3", "name": "第4周访视", "timing": "Day 28 ±3", "type": "treatment", "procedures": ["生命体征", "实验室检查", "疗效评价", "不良事件评估", "依从性评估"]},
                    {"visit": "V4", "name": "第8周访视", "timing": "Day 56 ±3", "type": "treatment", "procedures": ["生命体征", "实验室检查", "中期疗效评价", "不良事件评估", "依从性评估"]},
                    {"visit": "V5", "name": "第12周访视", "timing": "Day 84 ±5", "type": "treatment", "procedures": ["生命体征", "实验室检查", "主要疗效评价", "不良事件评估", "依从性评估"]},
                    {"visit": "V6", "name": "研究结束", "timing": "Day 90 ±5", "type": "end_of_study", "procedures": ["全面体格检查", "实验室检查", "最终疗效评价", "安全性评价", "研究完成评估"]},
                    {"visit": "FU", "name": "安全性随访", "timing": "Day 120", "type": "follow_up", "procedures": ["安全性随访", "迟发不良事件记录"]},
                ])
                return visits
            # 按方案随访月数均匀排布治疗期访视（含首周安全性访视）
            visits.append({"visit": "V2", "name": "第1周访视", "timing": "Day 7 ±2", "type": "treatment",
                           "procedures": ["生命体征", "不良事件评估", "依从性评估", "合并用药记录"]})
            interim = self._interim_months(months)
            idx = 3
            for mon in interim:
                visits.append({
                    "visit": f"V{idx}", "name": f"第{self._fmt_month(mon)}月访视",
                    "timing": f"Month {self._fmt_month(mon)} ±7 天", "type": "treatment",
                    "procedures": ["生命体征", "实验室检查", "疗效评价", "不良事件评估", "依从性评估"],
                })
                idx += 1
            visits.append({
                "visit": f"V{idx}", "name": f"研究结束（随访第{self._fmt_month(months)}月）",
                "timing": f"Month {self._fmt_month(months)} ±7 天", "type": "end_of_study",
                "procedures": ["全面体格检查", "实验室检查", "主要终点评价", "安全性评价", "研究完成评估"],
            })
            visits.append({"visit": "FU", "name": "安全性随访", "timing": f"研究结束后 30 天（Month {self._fmt_month(months)} 后）",
                           "type": "follow_up", "procedures": ["安全性随访", "迟发不良事件记录"]})
            return visits
        elif _key == "COHORT":
            if months is None:
                return [
                    {"visit": "V0", "name": "基线调查", "timing": "Month 0", "type": "baseline", "procedures": ["知情同意", "问卷调查", "体格检查", "生物样本采集"]},
                    {"visit": "V1", "name": "第6月随访", "timing": "Month 6", "type": "follow_up", "procedures": ["问卷调查", "暴露更新", "结局事件筛查"]},
                    {"visit": "V2", "name": "第12月随访", "timing": "Month 12", "type": "follow_up", "procedures": ["问卷调查", "体格检查", "实验室检查", "结局事件评估"]},
                    {"visit": "V3", "name": "第24月随访", "timing": "Month 24", "type": "follow_up", "procedures": ["全面评估", "生物样本采集", "结局事件评估"]},
                    {"visit": "V4", "name": "第36月随访", "timing": "Month 36", "type": "end_of_study", "procedures": ["终末评估", "全面体格检查", "实验室检查", "结局事件确认"]},
                ]
            visits = [{"visit": "V0", "name": "基线调查", "timing": "Month 0", "type": "baseline",
                       "procedures": ["知情同意", "问卷调查", "体格检查", "生物样本采集"]}]
            idx = 1
            for mon in self._interim_months(months):
                visits.append({
                    "visit": f"V{idx}", "name": f"第{self._fmt_month(mon)}月随访",
                    "timing": f"Month {self._fmt_month(mon)}", "type": "follow_up",
                    "procedures": ["问卷调查", "体格检查", "实验室检查", "结局事件评估"],
                })
                idx += 1
            visits.append({
                "visit": f"V{idx}", "name": f"终末随访（第{self._fmt_month(months)}月）",
                "timing": f"Month {self._fmt_month(months)}", "type": "end_of_study",
                "procedures": ["终末评估", "全面体格检查", "实验室检查", "结局事件确认"],
            })
            return visits
        elif _key == "CASE_CONTROL":
            return [
                {"visit": "V0", "name": "病例/对照入组", "timing": "入组时", "type": "baseline", "procedures": ["知情同意", "诊断确认", "暴露史调查", "生物样本采集"]},
                {"visit": "V1", "name": "资料补充", "timing": "入组后1周", "type": "follow_up", "procedures": ["补充调查", "样本检测", "数据核实"]},
            ]
        else:
            # 横断面研究 / 默认
            return [
                {"visit": "V0", "name": "横断面调查", "timing": "调查日", "type": "baseline", "procedures": ["知情同意", "问卷调查", "体格检查", "生物样本采集", "数据录入"]},
            ]

    # 时长单位换算为月的系数
    _DURATION_UNITS = (
        (r"(\d+(?:\.\d+)?)\s*(?:个)?年", 12.0),
        (r"(\d+(?:\.\d+)?)\s*(?:个)?月", 1.0),
        (r"(\d+(?:\.\d+)?)\s*(?:个)?周", 1.0 / 4.345),
        (r"(\d+(?:\.\d+)?)\s*天", 1.0 / 30.44),
    )

    @classmethod
    def _collect_months(cls, text: str) -> List[float]:
        """把文本中所有带单位的时长全部换算成月数返回"""
        found: List[float] = []
        for pattern, factor in cls._DURATION_UNITS:
            for m in re.finditer(pattern, text):
                found.append(float(m.group(1)) * factor)
        return found

    @classmethod
    def _parse_follow_up_months(cls, follow_up: Optional[str]) -> Optional[float]:
        """
        把方案随访安排文本解析为月数，解析不出返回 None。

        「治疗 12 周，随访至 24 周」这类多子句写法，早期实现按 年→月→周→天
        的固定顺序取首个匹配，会把治疗期 12 周误当成随访期，导致访视计划
        整体缩短一半、终末访视与方案随访期矛盾。因此改为：优先只看「随访」
        之后的子句，并在候选时长中取最长者。
        """
        if not follow_up:
            return None
        text = str(follow_up)
        idx = text.find("随访")
        if idx >= 0:
            tail = cls._collect_months(text[idx:])
            if tail:
                return max(tail)
        candidates = cls._collect_months(text)
        return max(candidates) if candidates else None

    @staticmethod
    def _interim_months(total: float) -> List[float]:
        """在随访期内排布中期访视时点（不含基线与终末）"""
        if total <= 1:
            return []
        if total <= 3:
            return [round(total / 2, 1)]
        if total <= 12:
            step = total / 4
            return [round(step * i, 1) for i in (1, 2, 3)]
        step = total / 4
        return [round(step * i) for i in (1, 2, 3)]

    @staticmethod
    def _fmt_month(value: float) -> str:
        return str(int(value)) if float(value).is_integer() else f"{value:.1f}"

    # ------------------------------------------------------------------
    # Schema / 字典构建
    # ------------------------------------------------------------------
    def _build_schema(self, title: str, fields: List[Dict[str, Any]]) -> Dict[str, Any]:
        properties: Dict[str, Dict[str, Any]] = {}
        required: List[str] = []
        for f in fields:
            name = f["field_name"]
            ftype = f.get("field_type", "text").lower()
            schema_item = dict(_TYPE_MAP.get(ftype, {"type": "string"}))
            schema_item["title"] = name
            if f.get("description"):
                schema_item["description"] = f["description"]
            options = f.get("options")
            if options and schema_item["type"] == "string":
                schema_item["enum"] = list(options)
            elif options and schema_item.get("type") == "array":
                schema_item["items"] = {"type": "string", "enum": list(options)}
            if schema_item["type"] in ("number", "integer"):
                if f.get("min") is not None:
                    schema_item["minimum"] = f["min"]
                if f.get("max") is not None:
                    schema_item["maximum"] = f["max"]
            if f.get("unit"):
                schema_item["unit"] = f["unit"]
            properties[name] = schema_item
            if f.get("required"):
                required.append(name)
        return {
            "$schema": "http://json-schema.org/draft-07/schema#",
            "title": title,
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        }

    def _build_dictionary(self, fields: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        dd: List[Dict[str, Any]] = []
        for f in fields:
            name = f["field_name"]
            dd.append({
                "field_name": name,
                "field_type": f.get("field_type", "text"),
                "description": f.get("description", ""),
                "required": bool(f.get("required", False)),
                "cdash_domain": f.get("domain", _CDash_DOMAIN.get(name, "CUSTOM")),
                "unit": f.get("unit"),
                "min": f.get("min"),
                "max": f.get("max"),
                "options": f.get("options"),
                # 病种模块字段携带的受控术语引用（codelist 键 + 编码值）
                "codelist": f.get("codelist"),
                "codelist_values": f.get("codelist_values"),
            })
        return dd

    def _group_fields(self, fields: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """按域分组"""
        domain_names = {
            "DM": "人口学与入组",
            "IE": "入排标准核查",
            "SC": "体格测量",
            "VS": "生命体征",
            "LB": "实验室检查",
            "EX": "试验用药",
            "EFFICACY": "疗效评价",
            "AE": "安全性评价",
            "CM": "合并用药",
            "COMP": "依从性评估",
            # 病种专属模块使用的域
            "STAGING": "分期与体能状态",
            "TUMOR": "肿瘤评估",
            "BIOMARKER": "生物标志物",
            "CARDIO": "心血管评估",
            "NEURO": "神经评估",
            "INFECT": "感染评估",
        }
        groups: Dict[str, List[Dict[str, Any]]] = {}
        for f in fields:
            domain = f.get("domain", "CUSTOM")
            groups.setdefault(domain, []).append({"field_name": f["field_name"], "required": f.get("required", False)})
        return [
            {"domain": d, "domain_name": domain_names.get(d, "其他"), "field_count": len(items), "fields": items}
            for d, items in groups.items()
        ]

    # ------------------------------------------------------------------
    # LLM 生成
    # ------------------------------------------------------------------
    # 上传方案原文注入提示词的总预算（字符）与单节上限。方案文档可能上万字，
    # 整篇注入会挤爆上下文；已被抽取进【设计基线】的章节（入排/终点/人群/随访）
    # 排到最后，避免同一段内容占用两份预算。
    _PROTO_CTX_BUDGET = 2500
    _PROTO_SECTION_CHARS = 600

    def _protocol_excerpt(
        self, protocol_sections: Optional[List[Dict[str, str]]],
    ) -> str:
        """
        把上传方案的章节摘录成提示词片段。

        只做长度裁剪与排序，不做任何语义改写；抽取不到章节时返回空串，
        调用方据此完全不写入该段，避免出现空标题误导 LLM 补写内容。
        """
        pairs = [
            (str(s.get("title") or "").strip(), str(s.get("content") or "").strip())
            for s in (protocol_sections or [])
            if isinstance(s, dict)
        ]
        pairs = [(k, v) for k, v in pairs if k or v]
        if not pairs:
            return ""
        try:
            from backend.modules.doc_ingest import _match_key
        except Exception:
            def _match_key(_title):  # type: ignore
                return None
        # 稳定排序：未进入设计基线的章节优先，其余保持原文顺序
        ranked = sorted(
            enumerate(pairs),
            key=lambda it: (1 if _match_key(it[1][0]) else 0, it[0]),
        )
        items: List[str] = []
        used = 0
        for _idx, (k, v) in ranked:
            if used >= self._PROTO_CTX_BUDGET:
                break
            room = min(self._PROTO_SECTION_CHARS, self._PROTO_CTX_BUDGET - used)
            body = v[:room]
            if len(v) > room:
                body += "…"
            piece = f"【{k or '正文'}】{body}" if body else f"【{k}】"
            items.append(piece)
            used += len(piece)
        return "\n".join(items)

    async def _llm_generate(
        self,
        llm,
        study_title: str,
        research_idea: str,
        specialty: str,
        study_type: str,
        protocol: Dict[str, Any],
        visit_schedule: Optional[List[Dict[str, Any]]],
        baseline: Optional[Dict[str, Any]] = None,
        sample_size_result: Optional[Dict[str, Any]] = None,
        protocol_sections: Optional[List[Dict[str, str]]] = None,
        disease_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """使用 LLM 智能生成 eCRF"""
        baseline = baseline or {}
        sample_size_result = sample_size_result or {}
        # 先用规则引擎生成基础结构（基线必须一并传入，否则 LLM 说明文档
        # 会描述一份与实际字段不同的表单）
        base = self._rule_generate(
            study_title, research_idea, specialty, study_type, visit_schedule,
            baseline, sample_size_result, disease_id,
        )

        # 把方案的终点/入排/人群/随访/样本量写进 prompt，
        # 否则 LLM 只能按通用模板写说明，与真实表单脱耦。
        design_lines: List[str] = []
        if baseline.get("primary_endpoint"):
            design_lines.append(f"主要终点: {baseline['primary_endpoint']}")
        secondary = baseline.get("secondary_endpoints")
        if secondary:
            if isinstance(secondary, (list, tuple)):
                secondary_text = "；".join(str(s) for s in secondary if s)
            else:
                secondary_text = str(secondary)
            if secondary_text:
                design_lines.append(f"次要终点: {secondary_text}")
        if baseline.get("population") or baseline.get("study_population"):
            design_lines.append(f"研究人群: {baseline.get('population') or baseline.get('study_population')}")
        for label, key in (("入选标准", "inclusion_criteria"), ("排除标准", "exclusion_criteria")):
            raw = baseline.get(key)
            if not raw:
                continue
            if isinstance(raw, (list, tuple)):
                items_text = "；".join(str(x).strip() for x in raw if str(x).strip())
            else:
                items_text = str(raw).strip()
            if items_text:
                design_lines.append(f"{label}: {items_text}")
        if baseline.get("follow_up"):
            design_lines.append(f"随访安排: {baseline['follow_up']}")
        if baseline.get("groups"):
            groups = baseline["groups"]
            groups_text = "；".join(str(g) for g in groups if g) if isinstance(groups, (list, tuple)) else str(groups)
            if groups_text:
                design_lines.append(f"分组设置: {groups_text}")
        ss_total = sample_size_result.get("total_sample_size") or sample_size_result.get("total")
        if ss_total:
            design_lines.append(f"计划样本量: {ss_total}")
        design_block = "\n".join(design_lines) if design_lines else "（方案未提供设计基线，以下说明不得凭空编造终点、入排标准与随访时点）"

        # 上传方案原文摘录。设计基线只保留结构化要素，原文里的检查项、
        # 实验室指标、访视窗口等细节要靠这一段传给 LLM。
        proto_excerpt = self._protocol_excerpt(protocol_sections)
        proto_block = (
            f"\n【上传研究方案原文摘录（仅可引用，不得改写）】\n{proto_excerpt}\n"
            if proto_excerpt else ""
        )

        # 让 LLM 补充和优化字段说明
        prompt = f"""你是一位临床试验数据管理专家。请根据以下研究信息，审查并优化已自动生成的 eCRF 字段列表。

研究标题: {study_title}
研究想法: {research_idea}
学科专科: {specialty}
研究类型: {study_type}

【本研究方案设计基线】
{design_block}
{proto_block}
当前已生成 {base['field_count']} 个字段，涵盖以下域:
{chr(10).join(f"- {g['domain_name']} ({g['field_count']}个字段)" for g in base['form_groups'])}

访视计划（共 {len(base.get('visit_schedule') or [])} 次）:
{chr(10).join(f"- {v.get('visit')} {v.get('name')}：{v.get('timing')}" for v in (base.get('visit_schedule') or []))}

请生成一份 Markdown 格式的 eCRF 设计说明文档，包含:
1. **eCRF 设计概述**: 说明设计思路和覆盖范围
2. **数据采集域**: 列出所有采集域及其用途
3. **访视计划**: 以表格形式展示访视安排
4. **关键字段说明**: 对重要字段（主要终点、安全性指标等）的采集要求
5. **质控要点**: 数据录入的质量控制建议
6. **CDISC 合规说明**: 与 CDASH 标准的对应关系

硬性要求:
- 终点、入排标准、人群、随访时点必须与上方【本研究方案设计基线】一致，不得改写或补充方案没有的内容；
- 基线未提供的信息，直接写「【需提供】」，不得编造数值或时点。

请用中文输出，专业准确。"""

        try:
            llm_reply = await llm.generate(
                prompt,
                temperature=0.2,
                system="你是一位临床数据管理专家，精通CDISC标准和eCRF设计。",
            )
            if llm_reply and isinstance(llm_reply, str):
                base["design_document"] = llm_reply
                base["generation_method"] = "llm_enhanced"
        except Exception as exc:
            logger.warning("eCRF 设计说明文档生成失败，保留规则引擎结果: %s", exc)

        return base
