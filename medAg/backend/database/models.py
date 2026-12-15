"""
数据库 ORM 模型
覆盖科研全流程的核心业务实体：
用户、项目、文献、论文、研究方案、标书、eCRF、临床数据、SAP、CSR、对话历史
开发环境使用 SQLite
"""
import uuid
from datetime import datetime
from typing import Any, Dict, Optional

from sqlalchemy import (
    Column,
    Integer,
    String,
    Text,
    DateTime,
    Float,
    Boolean,
    ForeignKey,
    JSON,
    UniqueConstraint,
    Index,
)
from sqlalchemy.orm import relationship, declarative_base

# ============================================================
# 声明式基类
# ============================================================
Base = declarative_base()


# ============================================================
# 通用 Mixin：统一主键与时间戳
# ============================================================
class TimestampMixin:
    """为模型统一提供创建时间与更新时间字段"""
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)


# ============================================================
# 用户
# ============================================================
class User(Base, TimestampMixin):
    """系统用户（科研人员）"""
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    username = Column(String(64), unique=True, index=True, nullable=False, comment="用户名")
    email = Column(String(128), unique=True, index=True, nullable=True, comment="邮箱")
    password_hash = Column(String(256), nullable=True, comment="密码哈希")
    # 功能角色：admin（系统管理员）/ hospital_admin（医院管理员）/ member（普通成员）
    role = Column(String(32), default="member", nullable=False,
                  comment="功能角色: admin/hospital_admin/member")
    is_active = Column(Boolean, default=True, nullable=False, comment="是否启用")
    last_login_at = Column(DateTime, nullable=True, comment="最近登录时间")
    # --- 会员相关（冗余列，避免每次鉴权都联表查 subscriptions）---
    # 取值: free / monthly / monthly_auto / yearly / hospital_license
    membership_plan = Column(String(32), default="free", nullable=False, comment="当前会员套餐")
    membership_expire_at = Column(DateTime, nullable=True, comment="会员到期时间；为空表示非会员")
    display_name = Column(String(64), nullable=True, comment="显示名称")

    # --- 三类身份与机构归属 ---
    # user_kind: system（系统管理员）/ hospital（医院用户）/ personal（个人用户）
    user_kind = Column(String(16), default="personal", nullable=False, index=True,
                       comment="身份类别: system/hospital/personal")
    hospital_id = Column(Integer, ForeignKey("hospitals.id", ondelete="SET NULL"),
                         nullable=True, index=True, comment="所属医院")
    department_id = Column(Integer, ForeignKey("departments.id", ondelete="SET NULL"),
                           nullable=True, index=True, comment="所属科室（仅医院科室用户）")

    # 关联关系
    projects = relationship("Project", back_populates="user", cascade="all, delete-orphan")
    chat_histories = relationship("ChatHistory", back_populates="user", cascade="all, delete-orphan")
    orders = relationship("Order", back_populates="user", cascade="all, delete-orphan")
    subscriptions = relationship("Subscription", back_populates="user", cascade="all, delete-orphan")
    library_folders = relationship("LibraryFolder", back_populates="user", cascade="all, delete-orphan")
    library_papers = relationship("LibraryPaper", back_populates="user", cascade="all, delete-orphan")
    library_tags = relationship("LibraryTag", back_populates="user", cascade="all, delete-orphan")
    hospital = relationship("Hospital", back_populates="users", foreign_keys=[hospital_id])
    department = relationship("Department", back_populates="users")


# ============================================================
# 医院与科室（医院用户体系）
# ============================================================
class Hospital(Base, TimestampMixin):
    """医院（机构授权主体，只停用不物理删除）"""
    __tablename__ = "hospitals"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(128), unique=True, nullable=False, comment="医院名称")
    is_active = Column(Boolean, default=True, nullable=False, comment="机构授权开关")
    license_expire_at = Column(DateTime, nullable=True, comment="授权到期时间；空=长期有效")
    seat_limit = Column(Integer, nullable=True, comment="席位上限；空=不限")
    remark = Column(String(255), nullable=True, comment="备注")

    departments = relationship("Department", back_populates="hospital",
                               cascade="all, delete-orphan")
    users = relationship("User", back_populates="hospital",
                         foreign_keys="User.hospital_id")


class Department(Base, TimestampMixin):
    """科室：院内组织实体与用户标识，不是登录主体"""
    __tablename__ = "departments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    hospital_id = Column(Integer, ForeignKey("hospitals.id", ondelete="CASCADE"),
                         nullable=False, index=True)
    name = Column(String(128), nullable=False, comment="科室名称（院内标识）")
    is_active = Column(Boolean, default=True, nullable=False)

    hospital = relationship("Hospital", back_populates="departments")
    users = relationship("User", back_populates="department")

    __table_args__ = (
        UniqueConstraint("hospital_id", "name", name="uq_department_hospital_name"),
    )


# ============================================================
# 会员订单与订阅
# ============================================================
class Order(Base, TimestampMixin):
    """会员支付订单"""
    __tablename__ = "orders"

    id = Column(Integer, primary_key=True, autoincrement=True)
    order_no = Column(String(64), unique=True, index=True, nullable=False, comment="订单号")
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    plan = Column(String(32), nullable=False, comment="套餐: monthly/monthly_auto/yearly")
    plan_name = Column(String(64), nullable=True, comment="套餐名称快照")
    amount = Column(Float, nullable=False, default=0.0, comment="金额（元）")
    period_days = Column(Integer, nullable=False, default=30, comment="有效期天数快照")
    # pending / paid / failed / refunded / cancelled
    status = Column(String(32), default="pending", nullable=False, index=True, comment="订单状态")
    pay_method = Column(String(32), nullable=True, comment="支付方式: mock/wechat/alipay")
    pay_trade_no = Column(String(128), nullable=True, comment="第三方支付流水号")
    paid_at = Column(DateTime, nullable=True, comment="支付完成时间")
    meta = Column(JSON, nullable=True, comment="扩展信息")

    user = relationship("User", back_populates="orders")


class Subscription(Base, TimestampMixin):
    """会员订阅记录（一次成功支付对应一段有效期）"""
    __tablename__ = "subscriptions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    order_id = Column(Integer, ForeignKey("orders.id", ondelete="SET NULL"), nullable=True, index=True)
    plan = Column(String(32), nullable=False, comment="套餐标识")
    plan_name = Column(String(64), nullable=True, comment="套餐名称快照")
    start_at = Column(DateTime, nullable=False, default=datetime.utcnow, comment="生效时间")
    expire_at = Column(DateTime, nullable=False, comment="到期时间")
    auto_renew = Column(Boolean, default=False, nullable=False, comment="是否连续包月")
    # active / expired / cancelled
    status = Column(String(32), default="active", nullable=False, index=True, comment="订阅状态")

    user = relationship("User", back_populates="subscriptions")


# ============================================================
# 项目
# ============================================================
class Project(Base, TimestampMixin):
    """科研项目：贯穿全流程的顶层容器"""
    __tablename__ = "projects"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    name = Column(String(255), nullable=False, comment="项目名称")
    description = Column(Text, nullable=True, comment="项目描述")
    specialty = Column(String(64), nullable=True, comment="所属专科")
    study_type = Column(String(64), nullable=True, comment="研究类型: RCT/队列/病例对照等")
    status = Column(String(32), default="draft", nullable=False, comment="状态: draft/active/archived")
    meta = Column(JSON, nullable=True, comment="项目扩展元数据")

    # 关联关系
    user = relationship("User", back_populates="projects")
    literatures = relationship("Literature", back_populates="project", cascade="all, delete-orphan")
    protocols = relationship("Protocol", back_populates="project", cascade="all, delete-orphan")
    proposals = relationship("Proposal", back_populates="project", cascade="all, delete-orphan")
    ecrf_forms = relationship("eCRFForm", back_populates="project", cascade="all, delete-orphan")
    clinical_data = relationship("ClinicalData", back_populates="project", cascade="all, delete-orphan")
    saps = relationship("SAP", back_populates="project", cascade="all, delete-orphan")
    csrs = relationship("CSR", back_populates="project", cascade="all, delete-orphan")


# ============================================================
# 文献
# ============================================================
class Literature(Base, TimestampMixin):
    """检索到的文献记录"""
    __tablename__ = "literatures"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    title = Column(String(512), nullable=False, comment="标题")
    authors = Column(Text, nullable=True, comment="作者列表")
    journal = Column(String(255), nullable=True, comment="期刊")
    year = Column(Integer, nullable=True, comment="发表年份")
    doi = Column(String(128), nullable=True, index=True, comment="DOI")
    pmid = Column(String(32), nullable=True, index=True, comment="PubMed ID")
    abstract = Column(Text, nullable=True, comment="摘要")
    keywords = Column(String(512), nullable=True, comment="关键词(逗号分隔)")
    source = Column(String(64), nullable=True, comment="来源数据库: pubmed/embase/cnki")
    pdf_path = Column(String(512), nullable=True, comment="本地 PDF 路径")
    is_duplicate = Column(Boolean, default=False, nullable=False, comment="是否重复文献")
    meta = Column(JSON, nullable=True, comment="扩展字段")

    # 关联关系
    project = relationship("Project", back_populates="literatures")
    papers = relationship("Paper", back_populates="literature", cascade="all, delete-orphan")


# ============================================================
# 论文（解析后的全文/结构化内容）
# ============================================================
class Paper(Base, TimestampMixin):
    """论文解析结果：可用于阅读理解与对比分析"""
    __tablename__ = "papers"

    id = Column(Integer, primary_key=True, autoincrement=True)
    literature_id = Column(Integer, ForeignKey("literatures.id", ondelete="CASCADE"), nullable=True, index=True)
    title = Column(String(512), nullable=False, comment="标题")
    content = Column(Text, nullable=True, comment="全文文本")
    summary = Column(Text, nullable=True, comment="结构化摘要(LLM 生成)")
    study_design = Column(String(64), nullable=True, comment="研究设计")
    population = Column(Text, nullable=True, comment="研究对象")
    intervention = Column(Text, nullable=True, comment="干预措施")
    outcomes = Column(Text, nullable=True, comment="结局指标")
    conclusions = Column(Text, nullable=True, comment="结论")
    doi = Column(String(128), nullable=True, comment="DOI")
    meta = Column(JSON, nullable=True, comment="扩展字段")

    # 关联关系
    literature = relationship("Literature", back_populates="papers")
    grade_assessments = relationship("GradeAssessment", back_populates="paper", cascade="all, delete-orphan")


# ============================================================
# GRADE 证据评价
# ============================================================
class GradeAssessment(Base, TimestampMixin):
    """GRADE 证据等级评价记录"""
    __tablename__ = "grade_assessments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True,
                     comment="归属用户；NULL 为加列前的历史无主数据")
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    paper_id = Column(Integer, ForeignKey("papers.id", ondelete="CASCADE"), nullable=True, index=True)
    title = Column(String(512), nullable=False, comment="评价标题（通常是结局指标名称）")
    outcome = Column(String(255), nullable=True, comment="结局指标")
    study_type = Column(String(64), nullable=True, comment="研究类型: RCT/observational")

    # GRADE 降级因素 (每个: none/serious/very_serious)
    risk_of_bias = Column(String(32), default="none", nullable=False, comment="偏倚风险")
    inconsistency = Column(String(32), default="none", nullable=False, comment="不一致性")
    indirectness = Column(String(32), default="none", nullable=False, comment="间接性")
    imprecision = Column(String(32), default="none", nullable=False, comment="不精确性")
    publication_bias = Column(String(32), default="none", nullable=False, comment="发表偏倚")

    # GRADE 升级因素 (仅观察性研究适用)
    large_effect = Column(Boolean, default=False, nullable=False, comment="大效应量")
    dose_response = Column(Boolean, default=False, nullable=False, comment="剂量反应关系")
    plausible_confounding = Column(Boolean, default=False, nullable=False, comment=" plausible 混杂因素")

    # 最终评价
    quality_level = Column(String(32), default="high", nullable=False, comment="证据等级: high/moderate/low/very_low")
    quality_score = Column(Integer, default=4, nullable=False, comment="证据得分(0-4)")
    effect_estimate = Column(Text, nullable=True, comment="效应量估计")
    confidence_interval = Column(String(128), nullable=True, comment="置信区间")
    notes = Column(Text, nullable=True, comment="备注")
    meta = Column(JSON, nullable=True, comment="扩展字段")

    # 关联关系
    paper = relationship("Paper", back_populates="grade_assessments")
    meta_analysis_studies = relationship("MetaAnalysisStudy", back_populates="grade_assessment", cascade="all, delete-orphan")
    meta_analyses = relationship("MetaAnalysis", back_populates="grade_assessment")


# ============================================================
# 论文质量诊断与期刊推荐
# ============================================================
class PaperDiagnosisReport(Base, TimestampMixin):
    """论文质量诊断报告（评分 + 可执行改进建议 + 期刊推荐）

    result 为整份诊断结果 JSON：总分/等级、六维明细（含问题、论文原句
    引用、改进建议）、优先改进项、期刊推荐与数据来源标注。journal 数据
    全部来自实时联网接口，严禁由模型编造，故与诊断结果一起原样存档。
    """
    __tablename__ = "paper_diagnosis_reports"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True,
                     comment="归属用户；NULL 为内部/历史无主数据")
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    paper_id = Column(Integer, ForeignKey("papers.id", ondelete="CASCADE"), nullable=True, index=True)
    title = Column(String(512), nullable=False, comment="论文标题（猜不出时用占位名）")
    overall_score = Column(Float, nullable=True, comment="总评分(0-100)")
    overall_grade = Column(String(8), nullable=True, comment="总体等级: A/B/C/D")
    llm_assessed = Column(Boolean, default=False, nullable=False, comment="评分是否由大模型生成（False=规则回退）")
    result = Column(JSON, nullable=True, comment="完整诊断结果（六维明细/改进建议/期刊推荐）")
    meta = Column(JSON, nullable=True, comment="扩展字段（文本长度、数据来源等）")


# ============================================================
# Meta 分析
# ============================================================
class MetaAnalysis(Base, TimestampMixin):
    """Meta 分析记录"""
    __tablename__ = "meta_analyses"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True,
                     comment="归属用户；NULL 为加列前的历史无主数据")
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    grade_assessment_id = Column(Integer, ForeignKey("grade_assessments.id", ondelete="SET NULL"), nullable=True, index=True)
    title = Column(String(512), nullable=False, comment="Meta 分析标题")
    outcome = Column(String(255), nullable=True, comment="结局指标")
    effect_measure = Column(String(32), default="OR", nullable=False, comment="效应量类型: OR/RR/RD/SMD")
    model_type = Column(String(32), default="random", nullable=False, comment="模型类型: fixed/random")

    # 合并效应量结果
    pooled_effect = Column(Float, nullable=True, comment="合并效应量")
    pooled_se = Column(Float, nullable=True, comment="合并标准误")
    pooled_ci_lower = Column(Float, nullable=True, comment="置信区间下限")
    pooled_ci_upper = Column(Float, nullable=True, comment="置信区间上限")
    pooled_p_value = Column(Float, nullable=True, comment="合并效应量 p 值")

    # 异质性检验结果
    q_statistic = Column(Float, nullable=True, comment="Cochran Q 统计量")
    q_df = Column(Integer, nullable=True, comment="Q 检验自由度")
    q_p_value = Column(Float, nullable=True, comment="Q 检验 p 值")
    i_squared = Column(Float, nullable=True, comment="I-squared 统计量(%)")
    tau_squared = Column(Float, nullable=True, comment="tau-squared (研究间方差)")

    # 发表偏倚检验结果
    egger_intercept = Column(Float, nullable=True, comment="Egger 检验截距")
    egger_p_value = Column(Float, nullable=True, comment="Egger 检验 p 值")
    begg_tau = Column(Float, nullable=True, comment="Begg 秩相关 tau")
    begg_p_value = Column(Float, nullable=True, comment="Begg 检验 p 值")

    # 森林图与漏斗图数据 (JSON)
    forest_plot_data = Column(JSON, nullable=True, comment="森林图数据(各研究效应量/权重/CI)")
    funnel_plot_data = Column(JSON, nullable=True, comment="漏斗图数据(各研究效应量/SE)")

    notes = Column(Text, nullable=True, comment="备注")
    meta = Column(JSON, nullable=True, comment="扩展字段")

    # 关联关系
    grade_assessment = relationship("GradeAssessment", back_populates="meta_analyses")
    studies = relationship("MetaAnalysisStudy", back_populates="meta_analysis", cascade="all, delete-orphan")


class MetaAnalysisStudy(Base, TimestampMixin):
    """Meta 分析纳入的单个研究数据"""
    __tablename__ = "meta_analysis_studies"

    id = Column(Integer, primary_key=True, autoincrement=True)
    meta_analysis_id = Column(Integer, ForeignKey("meta_analyses.id", ondelete="CASCADE"), nullable=False, index=True)
    grade_assessment_id = Column(Integer, ForeignKey("grade_assessments.id", ondelete="SET NULL"), nullable=True, index=True)
    study_label = Column(String(255), nullable=False, comment="研究标签(如 Author Year)")
    year = Column(Integer, nullable=True, comment="发表年份")

    # 二分类数据 (2x2 表)
    events_exp = Column(Integer, nullable=True, comment="实验组事件数")
    total_exp = Column(Integer, nullable=True, comment="实验组总数")
    events_ctrl = Column(Integer, nullable=True, comment="对照组事件数")
    total_ctrl = Column(Integer, nullable=True, comment="对照组总数")

    # 连续型数据
    mean_exp = Column(Float, nullable=True, comment="实验组均值")
    sd_exp = Column(Float, nullable=True, comment="实验组标准差")
    n_exp = Column(Integer, nullable=True, comment="实验组样本量")
    mean_ctrl = Column(Float, nullable=True, comment="对照组均值")
    sd_ctrl = Column(Float, nullable=True, comment="对照组标准差")
    n_ctrl = Column(Integer, nullable=True, comment="对照组样本量")

    # 计算结果
    effect_size = Column(Float, nullable=True, comment="效应量(lnOR/lnRR/SMD等)")
    standard_error = Column(Float, nullable=True, comment="标准误")
    ci_lower = Column(Float, nullable=True, comment="置信区间下限")
    ci_upper = Column(Float, nullable=True, comment="置信区间上限")
    weight = Column(Float, nullable=True, comment="研究权重(%)")

    meta = Column(JSON, nullable=True, comment="扩展字段")

    # 关联关系
    meta_analysis = relationship("MetaAnalysis", back_populates="studies")
    grade_assessment = relationship("GradeAssessment")


# ============================================================
# 研究方案
# ============================================================
class Protocol(Base, TimestampMixin):
    """临床研究方案"""
    __tablename__ = "protocols"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    title = Column(String(512), nullable=False, comment="方案标题")
    study_type = Column(String(64), nullable=True, comment="研究类型")
    specialty = Column(String(64), nullable=True, comment="专科")
    version = Column(String(32), default="1.0", nullable=False, comment="版本号")
    content = Column(JSON, nullable=False, comment="方案结构化内容")
    is_finalized = Column(Boolean, default=False, nullable=False, comment="是否定稿")

    # 关联关系
    project = relationship("Project", back_populates="protocols")


# ============================================================
# 课题标书
# ============================================================
class Proposal(Base, TimestampMixin):
    """课题标书（国自然/省/校级等）"""
    __tablename__ = "proposals"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    title = Column(String(512), nullable=False, comment="标书标题")
    template = Column(String(64), default="national_fund", nullable=False, comment="模板: national_fund/provincial/university")
    content = Column(JSON, nullable=False, comment="标书结构化内容")
    status = Column(String(32), default="draft", nullable=False, comment="状态: draft/submitted/approved")

    # 关联关系
    project = relationship("Project", back_populates="proposals")


# ============================================================
# eCRF 表单
# ============================================================
class eCRFForm(Base, TimestampMixin):
    """电子病例报告表设计"""
    __tablename__ = "ecrf_forms"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    study_title = Column(String(512), nullable=False, comment="研究标题")
    fields = Column(JSON, nullable=False, comment="字段定义列表")
    version = Column(String(32), default="1.0", nullable=False, comment="版本号")
    is_active = Column(Boolean, default=True, nullable=False, comment="是否启用")

    # 关联关系
    project = relationship("Project", back_populates="ecrf_forms")
    clinical_data = relationship("ClinicalData", back_populates="ecrf_form", cascade="all, delete-orphan")


# ============================================================
# 临床数据
# ============================================================
class ClinicalData(Base, TimestampMixin):
    """采集的临床数据记录"""
    __tablename__ = "clinical_data"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    ecrf_id = Column(Integer, ForeignKey("ecrf_forms.id", ondelete="CASCADE"), nullable=True, index=True)
    subject_id = Column(String(64), nullable=True, comment="受试者编号")
    record = Column(JSON, nullable=False, comment="数据记录内容")
    status = Column(String(32), default="draft", nullable=False, comment="状态: draft/verified/locked")
    query_count = Column(Integer, default=0, nullable=False, comment="数据疑问数")

    # 关联关系
    project = relationship("Project", back_populates="clinical_data")
    ecrf_form = relationship("eCRFForm", back_populates="clinical_data")


# ============================================================
# 统计分析计划 SAP
# ============================================================
class SAP(Base, TimestampMixin):
    """统计分析计划 (Statistical Analysis Plan)"""
    __tablename__ = "saps"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    title = Column(String(512), nullable=False, comment="SAP 标题")
    template = Column(String(64), default="ich_e9", nullable=False, comment="模板: ich_e9")
    content = Column(JSON, nullable=False, comment="SAP 结构化内容")
    is_finalized = Column(Boolean, default=False, nullable=False, comment="是否定稿")

    # 关联关系
    project = relationship("Project", back_populates="saps")
    csrs = relationship("CSR", back_populates="sap", cascade="all, delete-orphan")


# ============================================================
# 临床研究报告 CSR
# ============================================================
class CSR(Base, TimestampMixin):
    """临床研究报告 (Clinical Study Report)"""
    __tablename__ = "csrs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    sap_id = Column(Integer, ForeignKey("saps.id", ondelete="CASCADE"), nullable=True, index=True)
    title = Column(String(512), nullable=False, comment="CSR 标题")
    template = Column(String(64), default="ich_e3", nullable=False, comment="模板: ich_e3")
    content = Column(JSON, nullable=False, comment="CSR 结构化内容")
    is_finalized = Column(Boolean, default=False, nullable=False, comment="是否定稿")

    # 关联关系
    project = relationship("Project", back_populates="csrs")
    sap = relationship("SAP", back_populates="csrs")


# ============================================================
# 对话会话
# ============================================================
class Conversation(Base, TimestampMixin):
    """对话会话：每个会话包含独立的消息上下文"""
    __tablename__ = "conversations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # 归属用户：nullable 是为了兼容加列之前产生的历史会话（视为公共/无主）
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True, comment="归属用户")
    title = Column(String(255), default="新对话", nullable=False, comment="会话标题")
    summary = Column(Text, nullable=True, comment="会话摘要（自动生成）")
    is_archived = Column(Boolean, default=False, nullable=False, comment="是否归档")
    message_count = Column(Integer, default=0, nullable=False, comment="消息数量")

    # 关联关系
    messages = relationship("ConversationMessage", back_populates="conversation", cascade="all, delete-orphan", order_by="ConversationMessage.id")


class ConversationMessage(Base, TimestampMixin):
    """会话消息记录"""
    __tablename__ = "conversation_messages"

    id = Column(Integer, primary_key=True, autoincrement=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True)
    role = Column(String(16), nullable=False, comment="角色: user/ai")
    content = Column(Text, nullable=False, comment="消息内容")
    module = Column(String(64), default="general", nullable=True, comment="识别到的功能模块")
    suggestions = Column(JSON, nullable=True, comment="推荐建议问题列表")
    meta = Column(JSON, nullable=True, comment="消息元数据：附件、渲染数据、重生成记录")

    # 关联关系
    conversation = relationship("Conversation", back_populates="messages")


# ============================================================
# 输入框附件与引用（上传文件 / 截图 / 网页 / 笔记 / 知识库 / 对话引用）
# ============================================================
class ChatAttachment(Base, TimestampMixin):
    """
    对话输入框附件：统一承载 7 类引用来源。
    kind 取值：
      file        本地上传的文件（PDF/Word/Excel/CSV/TXT/Markdown）
      screenshot  截图（粘贴或上传的图片）
      webpage     引用网页（抓取正文）
      deliverable 添加项目内已有文件（交付物）
      note        引用笔记
      knowledge   引用知识库文档
      conversation 引用其他对话
    """
    __tablename__ = "chat_attachments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="CASCADE"), nullable=True, index=True)
    kind = Column(String(24), nullable=False, index=True, comment="附件类型")
    title = Column(String(512), nullable=False, comment="展示标题")
    source = Column(String(1024), nullable=True, comment="来源：文件名 / URL / 引用 ID")
    file_path = Column(String(1024), nullable=True, comment="本地落盘路径")
    mime_type = Column(String(128), nullable=True, comment="MIME 类型")
    size = Column(Integer, nullable=True, comment="字节大小")
    content = Column(Text, nullable=True, comment="提取出的可注入文本")
    char_count = Column(Integer, default=0, nullable=False, comment="提取文本字符数")
    meta = Column(JSON, nullable=True, comment="附加元信息")


class Note(Base, TimestampMixin):
    """科研笔记：可被对话引用"""
    __tablename__ = "notes"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # 归属用户：历史笔记为 NULL（无主），仅管理员可见全部
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True, comment="归属用户")
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True)
    title = Column(String(255), default="未命名笔记", nullable=False, comment="笔记标题")
    content = Column(Text, default="", nullable=False, comment="笔记正文（Markdown）")
    tags = Column(JSON, nullable=True, comment="标签列表")
    is_pinned = Column(Boolean, default=False, nullable=False, comment="是否置顶")


class KnowledgeBase(Base, TimestampMixin):
    """知识库：文档集合，可被对话整体或按文档引用"""
    __tablename__ = "knowledge_bases"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # 归属用户：历史知识库为 NULL（无主）
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True, comment="归属用户")
    name = Column(String(255), nullable=False, comment="知识库名称")
    description = Column(Text, nullable=True, comment="知识库说明")
    doc_count = Column(Integer, default=0, nullable=False, comment="文档数量")

    documents = relationship(
        "KnowledgeDoc",
        back_populates="knowledge_base",
        cascade="all, delete-orphan",
        order_by="KnowledgeDoc.id",
    )


class KnowledgeDoc(Base, TimestampMixin):
    """知识库文档：存放已提取的纯文本，供检索与引用"""
    __tablename__ = "knowledge_docs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    kb_id = Column(Integer, ForeignKey("knowledge_bases.id", ondelete="CASCADE"), nullable=False, index=True)
    title = Column(String(512), nullable=False, comment="文档标题")
    source = Column(String(1024), nullable=True, comment="来源：文件名或 URL")
    file_path = Column(String(1024), nullable=True, comment="本地落盘路径")
    content = Column(Text, default="", nullable=False, comment="提取出的正文")
    char_count = Column(Integer, default=0, nullable=False, comment="正文字符数")

    knowledge_base = relationship("KnowledgeBase", back_populates="documents")


# ============================================================
# 对话历史（旧版，保留兼容）
# ============================================================
class ChatHistory(Base, TimestampMixin):
    """AI 对话历史记录"""
    __tablename__ = "chat_histories"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)
    module = Column(String(64), default="general", nullable=False, comment="所属功能模块")
    message = Column(Text, nullable=False, comment="用户消息")
    reply = Column(Text, nullable=True, comment="AI 回复")
    context = Column(JSON, nullable=True, comment="对话上下文")
    suggestions = Column(JSON, nullable=True, comment="推荐建议问题列表")

    # 关联关系
    user = relationship("User", back_populates="chat_histories")


# ============================================================
# 聊天内容任务编排
# ============================================================
class TaskFlow(Base, TimestampMixin):
    """任务编排流：由一段聊天会话内容解析出的一组可执行任务节点。

    与既有「项目自动完成」（ProjectAutoComplete 的固定阶段流水线）的区别：
    阶段流水线是项目级、固定的、不可编辑；本表承载的是**从聊天内容动态抽取**
    的、**用户可增删改与配置依赖**的任务流。
    """
    __tablename__ = "task_flows"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # 归属用户：与其它会话类资源一致，NULL 为历史无主数据
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True, comment="归属用户")
    project_id = Column(Integer, ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True, comment="关联项目")
    # 来源会话：任务流由此会话内容解析而来，用于回溯原始聊天上下文
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True, comment="来源会话")
    title = Column(String(255), nullable=False, comment="任务流标题")
    description = Column(Text, nullable=True, comment="任务流说明")
    # draft / active / completed / archived
    status = Column(String(32), default="draft", nullable=False, index=True, comment="状态")
    # 编排元数据：解析方式(llm/rule)、来源消息范围、原始需求等
    meta = Column(JSON, nullable=True, comment="编排元数据")

    tasks = relationship(
        "TaskItem",
        back_populates="flow",
        cascade="all, delete-orphan",
        order_by="TaskItem.order_index",
    )


class TaskItem(Base, TimestampMixin):
    """任务节点：任务流中的一个可执行单元，支持依赖配置。

    依赖以 depends_on 存**同流内其它节点的 id 列表**（JSON 数组）而非独立
    关联表：本系统的依赖只用于「拓扑排序 + 前置完成校验」，不需要反向追溯
    依赖边自身的属性，用 JSON 更贴合仓库既有风格（meta/fields 等均为 JSON）。
    """
    __tablename__ = "task_items"

    id = Column(Integer, primary_key=True, autoincrement=True)
    flow_id = Column(Integer, ForeignKey("task_flows.id", ondelete="CASCADE"), nullable=False, index=True, comment="所属任务流")
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True, comment="归属用户")
    title = Column(String(255), nullable=False, comment="任务标题")
    description = Column(Text, nullable=True, comment="任务描述")
    assignee = Column(String(128), nullable=True, comment="执行人")
    due_at = Column(DateTime, nullable=True, comment="截止时间（可解析时写入）")
    due_text = Column(String(128), nullable=True, comment="截止时间原文（如「下周五」）")
    # high / medium / low
    priority = Column(String(16), default="medium", nullable=False, comment="优先级")
    # pending / ready / running / done / failed / blocked
    status = Column(String(16), default="pending", nullable=False, index=True, comment="任务状态")
    # 关联的生成模块（如 protocol_generation）：非空时节点可被引擎实际执行
    module = Column(String(64), nullable=True, comment="关联模块标识")
    order_index = Column(Integer, default=0, nullable=False, comment="节点顺序")
    depends_on = Column(JSON, nullable=True, comment="依赖的同流节点 id 列表")
    # 来源回溯：本节点由哪条会话消息解析而来
    source_conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True, index=True, comment="来源会话")
    source_message_id = Column(Integer, ForeignKey("conversation_messages.id", ondelete="SET NULL"), nullable=True, index=True, comment="来源消息")
    # 执行结果：引擎产出摘要、质检分数、交付物文件名等
    meta = Column(JSON, nullable=True, comment="执行结果与扩展信息")

    flow = relationship("TaskFlow", back_populates="tasks")


class TaskConfirmation(Base, TimestampMixin):
    """「待确认事项 / 请确认事项」的结构化条目及其用户决策记录。

    设计要点：
    - 事项正文由交付物实时解析得到，本表**只落库用户对某一事项的决策**，
      因此用 (task_id, item_key) 唯一约束保证幂等：同一事项重复提交只更新原行。
    - item_key 由「来源 + 序号 + 内容指纹」构成。交付物被重新生成后内容指纹
      发生变化，旧决策行不再被解析结果命中，于是自动表现为「待重新确认」，
      既不丢审计痕迹，也避免把过期决策误当成当前有效决策。
    """
    __tablename__ = "task_confirmations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    task_id = Column(Integer, ForeignKey("task_items.id", ondelete="CASCADE"),
                     nullable=False, index=True, comment="归属任务节点")
    flow_id = Column(Integer, ForeignKey("task_flows.id", ondelete="CASCADE"),
                     nullable=True, index=True, comment="归属任务流（便于按流查询）")
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"),
                     nullable=True, index=True, comment="决策人")
    # structured：模型输出的 medag-confirm 结构化确认块解析而来；
    # node：节点预置的「请确认事项」；deliverable：交付物正文解析而来（回退通道）
    source = Column(String(16), default="deliverable", nullable=False, comment="事项来源")
    item_key = Column(String(128), nullable=False, comment="事项稳定标识（来源+序号+内容指纹）")
    content_hash = Column(String(64), nullable=True, comment="事项内容指纹，用于识别交付物变更导致的失效")
    title = Column(String(255), nullable=True, comment="事项标题（简短）")
    detail = Column(Text, nullable=True, comment="事项完整说明")
    # high / medium / low
    risk = Column(String(16), default="medium", nullable=False, comment="风险等级")
    # pending / agree / reject / supplement
    decision = Column(String(16), default="pending", nullable=False, index=True, comment="用户选择")
    note = Column(Text, nullable=True, comment="补充说明")
    batch_id = Column(String(64), nullable=True, comment="本次提交批次号，便于审计同一批决策")
    decided_at = Column(DateTime, nullable=True, comment="决策时间")

    __table_args__ = (
        UniqueConstraint("task_id", "item_key", name="uq_task_confirmation_item"),
    )


# ============================================================
# 用户级大模型配置（按用户隔离）
# ============================================================
class UserLlmModel(Base, TimestampMixin):
    """用户私有的大模型配置。

    隔离原则：每一行只属于一个用户（user_id），任何查询/使用都必须带
    user_id 过滤，用户只能看到与使用自己的配置。系统内置的「维塔大模型」
    不落库、不允许删改，由代码常量统一提供（见 llm_models 服务），因此
    本表不设 user_id 为空的共享行。

    每用户至多一个活跃模型：is_active=True 的行表示该用户当前选择；
    用户未显式选择任何模型时，解析层回退到内置维塔大模型。
    """
    __tablename__ = "user_llm_models"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # 配置对外暴露的稳定标识（UUID 字符串），路由参数使用它而非自增主键，
    # 避免自增 id 被遍历枚举。
    config_uid = Column(String(64), unique=True, index=True, nullable=False)
    user_id = Column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False, index=True, comment="归属用户",
    )
    name = Column(String(128), nullable=False, comment="显示名称")
    # openai / deepseek / qwen / custom（均走 OpenAI 兼容协议）
    provider = Column(String(32), default="custom", nullable=False)
    # 真实密钥仅服务端持有，列表接口一律脱敏；维塔等免密模型可为空
    api_key = Column(Text, nullable=True, comment="API Key（密文存储于服务端，不外显）")
    base_url = Column(String(512), nullable=True, comment="OpenAI 兼容接口基础地址")
    model = Column(String(128), nullable=True, comment="模型名")
    enabled = Column(Boolean, default=True, nullable=False, comment="是否启用")
    is_active = Column(Boolean, default=False, nullable=False, index=True,
                       comment="是否为该用户当前活跃模型（每用户至多一个）")

    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_user_llm_model_name"),
    )


# ============================================================
# 数据库初始化
# ============================================================
def _backfill_user_kinds(engine) -> None:
    """存量身份回填：admin→system，researcher→personal/member。幂等。

    仅作用于 user_kind 为空的旧行，避免覆盖已是三类体系的数据。
    """
    from sqlalchemy import text

    with engine.connect() as conn:
        conn.execute(text(
            "UPDATE users SET user_kind='system' "
            "WHERE role='admin' AND (user_kind IS NULL OR user_kind='');"
        ))
        conn.execute(text(
            "UPDATE users SET user_kind='personal', role='member' "
            "WHERE role='researcher' AND (user_kind IS NULL OR user_kind='');"
        ))
        conn.commit()


def _run_migrations(engine) -> None:
    """
    执行轻量级数据库迁移（SQLite 兼容）。
    处理建表后无法通过 create_all 自动完成的列定义变更。
    """
    from sqlalchemy import text, inspect

    inspector = inspect(engine)

    # ------------------------------------------------------------
    # users 表：补齐会员相关列
    # SQLite 支持 ALTER TABLE ADD COLUMN，无需重建表；
    # 但不支持一次加多列，也不支持 IF NOT EXISTS，故逐列判断。
    # ------------------------------------------------------------
    if inspector.has_table("users"):
        user_cols = {col["name"] for col in inspector.get_columns("users")}
        _add_cols = [
            ("membership_plan", "VARCHAR(32) NOT NULL DEFAULT 'free'"),
            ("membership_expire_at", "DATETIME"),
            ("display_name", "VARCHAR(64)"),
            # 旧库加列必须可空且无 DEFAULT：否则 SQLite 会用默认值立即填满
            # 所有历史行（admin 也变成 personal），回填就无法按旧 role 区分。
            # 历史行先为 NULL，再由 _backfill_user_kinds 按 role 纠正；
            # 新行的 NOT NULL/DEFAULT 由 ORM 模型（create_all）保证。
            ("user_kind", "VARCHAR(16)"),
            ("hospital_id", "INTEGER"),
            ("department_id", "INTEGER"),
        ]
        _pending = [(n, d) for n, d in _add_cols if n not in user_cols]
        if _pending:
            with engine.connect() as conn:
                for name, ddl in _pending:
                    conn.execute(text(f"ALTER TABLE users ADD COLUMN {name} {ddl};"))
                conn.commit()
        # 旧库（无 user_kind 概念）回填三类身份：
        # 新库列由 DEFAULT 覆盖，但历史 admin/researcher 行仍需按角色纠正
        # kind（admin→system；researcher→personal 且 role→member）。
        if "user_kind" not in user_cols:
            _backfill_user_kinds(engine)

    # ------------------------------------------------------------
    # 会话 / 笔记 / 知识库 / GRADE / Meta：补齐归属列 user_id
    # 这几张表原本没有任何归属字段，导致数据在用户之间完全共享。
    # 加列后历史数据 user_id 为 NULL，按「无主」处理：普通用户看不到，
    # 避免把加列之前别人产生的数据错误地划给某一个人。
    # ------------------------------------------------------------
    for _tbl in ("conversations", "notes", "knowledge_bases",
                 "grade_assessments", "meta_analyses"):
        if not inspector.has_table(_tbl):
            continue
        _cols = {col["name"] for col in inspector.get_columns(_tbl)}
        if "user_id" in _cols:
            continue
        with engine.connect() as conn:
            conn.execute(text(f"ALTER TABLE {_tbl} ADD COLUMN user_id INTEGER;"))
            conn.execute(text(
                f"CREATE INDEX IF NOT EXISTS ix_{_tbl}_user_id ON {_tbl} (user_id);"
            ))
            conn.commit()

    # ------------------------------------------------------------
    # 会话消息：补齐元数据列，供历史消息复现、覆盖更新与渲染态恢复使用
    # ------------------------------------------------------------
    if inspector.has_table("conversation_messages"):
        _cols = {col["name"] for col in inspector.get_columns("conversation_messages")}
        if "meta" not in _cols:
            with engine.connect() as conn:
                conn.execute(text("ALTER TABLE conversation_messages ADD COLUMN meta JSON;"))
                conn.commit()

    if not inspector.has_table("projects"):
        return  # 表还不存在，create_all 会按最新 schema 创建

    columns = {col["name"]: col for col in inspector.get_columns("projects")}
    user_id_col = columns.get("user_id")

    # 检查 user_id 是否仍为 NOT NULL（旧 schema），需要改为 nullable
    if user_id_col and not user_id_col.get("nullable", True):
        with engine.connect() as conn:
            # SQLite 不支持 ALTER COLUMN，需重建表
            # 1. 重命名旧表
            conn.execute(text("ALTER TABLE projects RENAME TO projects_old;"))
            # 2. 删除旧表遗留的同名索引（SQLite rename 不会重命名索引）
            conn.execute(text("DROP INDEX IF EXISTS ix_projects_user_id;"))
            conn.commit()
        # 3. 用最新 schema 创建新 projects 表
        Base.metadata.remove(Project.__table__)
        Base.metadata.create_all(bind=engine, tables=[Project.__table__])
        with engine.connect() as conn:
            # 4. 迁移已有数据（user_id 置 NULL）
            conn.execute(text("""
                INSERT INTO projects (id, user_id, name, description, specialty, study_type, status, meta, created_at, updated_at)
                SELECT id, NULL, name, description, specialty, study_type, status, meta, created_at, updated_at
                FROM projects_old;
            """))
            # 5. 删除旧表
            conn.execute(text("DROP TABLE projects_old;"))
            conn.commit()


def _migrate_legacy_llm_models(engine) -> None:
    """把旧版全局大模型配置（settings.json 的 llm_models）一次性迁移到
    user_llm_models，归属到默认管理员（首个 role='admin' 用户）。

    背景：多用户隔离改造前，模型是全局共享的，所有界面上看到的都是同一组
    配置；改造后模型按用户隔离且默认只有内置维塔。为避免管理员（通常就是
    改造前的实际配置人）升级后发现旧模型「消失」，启动时做一次幂等迁移。

    幂等保证（满足任一即跳过）：
      - settings.json 中已写 llm_models_migrated=true；
      - 管理员名下已有任何个人模型（手工加过 / 已迁移过）；
      - 不存在管理员或旧配置为空。
    旧 settings.json 的 llm_models 字段保留不删（仅作备份），系统改从
    user_llm_models 读取。任何异常只记日志，不阻断应用启动。
    """
    import logging

    log = logging.getLogger(__name__)
    try:
        from sqlalchemy.orm import Session as OrmSession

        from backend.config import _load_settings_file, _save_settings_file

        file_settings = _load_settings_file()
        if file_settings.get("llm_models_migrated"):
            return
        legacy_models = file_settings.get("llm_models") or []
        if not legacy_models:
            # 没有旧配置也落标记，避免每次启动重复检查
            file_settings["llm_models_migrated"] = True
            _save_settings_file(file_settings)
            return

        with OrmSession(engine) as db:
            admin = db.query(User).filter(User.role == "admin").order_by(User.id.asc()).first()
            if admin is None:
                log.warning("旧版全局大模型迁移跳过：系统中尚无管理员用户")
                return
            # 会话关闭前取出标量属性，避免 DetachedInstanceError
            admin_id = int(admin.id)
            admin_name = admin.username
            # 管理员已有个人模型 → 视为迁移过，避免重复导入
            existed = db.query(UserLlmModel).filter(
                UserLlmModel.user_id == admin_id
            ).count()
            if existed:
                file_settings["llm_models_migrated"] = True
                _save_settings_file(file_settings)
                return

            active_uid = file_settings.get("active_model_id")
            migrated = 0
            for cfg in legacy_models:
                uid = cfg.get("id")
                name = (cfg.get("name") or "未命名模型").strip() or "未命名模型"
                provider = (cfg.get("provider") or "custom").lower()
                # 旧数据理论上不会出现 vita；出现则归一为 custom
                if provider == "vita":
                    provider = "custom"
                # uid 异常时退化为新 UUID；同名在库内本就有唯一约束，旧全局配置
                # 同名概率极低，若冲突由异常保护整体回滚
                row = UserLlmModel(
                    config_uid=uid or str(uuid.uuid4()),
                    user_id=admin_id,
                    name=name,
                    provider=provider,
                    api_key=cfg.get("api_key") or "",
                    base_url=(cfg.get("base_url") or "").strip(),
                    model=cfg.get("model") or "",
                    enabled=bool(cfg.get("enabled", True)),
                    is_active=(uid is not None and uid == active_uid),
                )
                db.add(row)
                migrated += 1
            db.commit()

        file_settings["llm_models_migrated"] = True
        _save_settings_file(file_settings)
        log.info("已将 %s 个旧版全局大模型配置迁移至管理员 %s(user_id=%s)",
                 migrated, admin_name, admin_id)
    except Exception as e:  # 迁移失败不应阻断启动，用户仍可用内置维塔
        log.warning("旧版全局大模型配置迁移失败（不影响启动，可手工重建）: %s", e)


# ============================================================
# 个人文献库
# ============================================================
class LibraryFolder(Base, TimestampMixin):
    """个人文献库文件夹"""
    __tablename__ = "library_folders"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    parent_id = Column(Integer, ForeignKey("library_folders.id", ondelete="SET NULL"), nullable=True)
    name = Column(String(128), nullable=False)
    description = Column(String(255), nullable=True)
    color = Column(String(16), nullable=True)

    __table_args__ = (
        UniqueConstraint("user_id", "parent_id", "name", name="uq_library_folders_user_parent_name"),
    )

    user = relationship("User", back_populates="library_folders")
    parent = relationship("LibraryFolder", remote_side=[id], backref="children")
    papers = relationship("LibraryPaper", back_populates="folder")


class LibraryTag(Base, TimestampMixin):
    """个人文献库标签"""
    __tablename__ = "library_tags"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(64), nullable=False)
    color = Column(String(16), nullable=True)

    __table_args__ = (
        UniqueConstraint("user_id", "name", name="uq_library_tags_user_name"),
    )

    user = relationship("User", back_populates="library_tags")


class LibraryPaper(Base, TimestampMixin):
    """个人文献库收藏论文"""
    __tablename__ = "library_papers"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    folder_id = Column(Integer, ForeignKey("library_folders.id", ondelete="SET NULL"), nullable=True)
    paper_id = Column(Integer, ForeignKey("papers.id", ondelete="SET NULL"), nullable=True)
    literature_id = Column(Integer, ForeignKey("literatures.id", ondelete="SET NULL"), nullable=True)
    doi = Column(String(128), nullable=True)
    title = Column(String(512), nullable=True)
    journal = Column(String(255), nullable=True)
    year = Column(Integer, nullable=True)
    abstract = Column(Text, nullable=True)
    tags_json = Column(JSON, nullable=True)
    meta = Column(JSON, nullable=True)

    __table_args__ = (
        Index("ix_library_papers_user_folder_doi", "user_id", "folder_id", "doi"),
        Index("ix_library_papers_user_folder_title", "user_id", "folder_id", "title"),
    )

    user = relationship("User", back_populates="library_papers")
    folder = relationship("LibraryFolder", back_populates="papers")


# ============================================================
# 用户反馈（问题上报）
# ============================================================
class Feedback(Base, TimestampMixin):
    """用户提交的问题反馈 / 建议（入口在页面右上角，仅登录用户可提交）"""
    __tablename__ = "feedbacks"

    id = Column(Integer, primary_key=True, autoincrement=True)
    # 提交人：用户被删除时保留反馈内容，故置空而非级联删除
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"),
                     nullable=True, index=True, comment="提交人")
    # bug（功能异常）/ suggestion（功能建议）/ content（内容不准确）/ other
    category = Column(String(32), default="bug", nullable=False, comment="反馈类型")
    title = Column(String(200), nullable=True, comment="问题标题（选填）")
    content = Column(Text, nullable=False, comment="问题描述")
    contact = Column(String(128), nullable=True, comment="联系方式（选填）")
    # open / processing / closed
    status = Column(String(16), default="open", nullable=False, index=True, comment="处理状态")
    # 排查用上下文：提交时的 User-Agent（含客户端/系统信息）
    client_info = Column(String(512), nullable=True, comment="客户端上下文（UA）")

    __table_args__ = (
        Index("ix_feedbacks_user_created", "user_id", "created_at"),
    )


def init_db(drop_all: bool = False) -> None:
    """
    初始化数据库：创建所有数据表
    :param drop_all: 是否先删除已存在的表（开发调试用，谨慎在生产环境开启）
    """
    # 延迟导入避免循环依赖
    from backend.database.connection import engine

    if drop_all:
        Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    # 执行轻量级迁移（处理已有表的 schema 变更）
    _run_migrations(engine)
    # 旧版全局大模型配置一次性迁移给默认管理员（用户隔离体系升级）
    _migrate_legacy_llm_models(engine)


if __name__ == "__main__":
    # 直接运行此文件即可初始化数据库
    init_db()
    print("数据库初始化完成")
