# 科研全流程 AI-Agent 技术实现方案

**日期**：2026-07-28  
**类型**：技术实现说明  

---

## 📌 执行摘要

- **核心目标**：详细说明 11 个科研功能模块的技术实现方案，包括算法、架构、API 设计
- **关键技术**：RAG（检索增强生成）+ 函数调用 + 多 Agent 协作 + 沙盒代码执行
- **时间估算**：35天

---

## 🎯 核心结论卡片

| 项目 | 内容 |
|------|------|
| **推荐架构** | Hook+Loop 双引擎 + 多 Agent 协作 + 沙盒隔离 |
| **技术栈** | FastAPI + PostgreSQL + Milvus + Docker + Kafka |
| **AI 模型** | 7B 小模型（简单质控）+ 70B 大模型（复杂推理）+ 开源科研模型 |
| **实现方法** | RAG 检索 + 函数调用 + 代码沙盒执行 + 多轮对话优化 |
| **风险等级** | 中（主要风险：医学准确性验证、数据隐私合规） |

---

## 1. 文献检索与智能去重（R004）

### 1.1 功能说明

**场景**：医生输入 PICO 问题（如"二甲双胍 vs 胰岛素治疗 2 型糖尿病的有效性和安全性比较"），系统自动检索 PubMed/CNKI/Wanfang 数据库，去重并返回 Top 20 相关文献。

**用户故事**：

- 作为科研医生，我希望输入一个临床问题，自动获取最新文献
- 作为研究人员，我希望对检索结果进行智能去重，避免重复阅读相似论文
- 作为学术管理者，我希望追踪某个领域的最新研究进展

### 1.2 技术实现

#### 1.2.1 架构图

```
┌─────────────────────────────────────────────────────────────────┐
│                        文献检索与去重模块                          │
├─────────────────────────────────────────────────────────────────┤
│  用户输入 (自然语言)                                              │
│         ↓                                                       │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────┐      │
│  │ PICO 提取     │───→│ 查询构建      │───→│ 多库并行检索   │      │
│  │ NLP 解析      │    │ (PubMed/     │    │ (1000+ 文献)  │      │
│  │ - Population│    │   CNKI/      │    │              │      │
│  │ Intervention│    │   Wanfang)   │    │              │      │
│  │ Comparison  │    │              │    │              │      │
│  │ Outcome     │    │              │    │              │      │
│  └──────────────┘    └──────────────┘    └──────┬───────┘      │
│                                                  ↓              │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │              去重与排序引擎                              │    │
│  │  ┌──────────────┐    ┌──────────────┐    ┌─────────┐   │    │
│  │  │ 向量去重      │    │ 标题/摘去重    │    │ 相关性   │   │    │
│  │  │ Milvus       │    │ 编辑距离      │    │ 排序     │   │    │
│  │  │ Embedding    │    │ Jaccard      │    │ BM25    │   │    │
│  │  └──────────────┘    └──────────────┘    └────┬────┘   │    │
│  └────────────────────────────────────────────────┼───────┘    │
│                                                  ↓              │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │              结果展示与导出                             │    │
│  │  - PDF 下载链接  - 引用格式 (GB/T7714)  - PRISMA 流程图 │    │
│  └─────────────────────────────────────────────────────────┘    │
└─────────────────────────────────────────────────────────────────┘
```

#### 1.2.2 核心技术

**PICO 框架提取（NLP 解析）**：
- **技术方案**：RoBERTa 医学 NLP 模型微调 + 规则模板
- **实现方法**：
```python
from transformers import AutoTokenizer, AutoModel
import spacy

class PICOExtractor:
    def __init__(self):
        self.tokenizer = AutoTokenizer.from_pretrained("hfl/chinese-roberta-wwm-ext")
        self.model = AutoModel.from_pretrained("hfl/chinese-roberta-wwm-ext")
        self.nlp = spacy.load("zh_core_web_sm")
    
    def extract_pico(self, query: str) -> dict:
        """
        从自然语言问题中提取 PICO 要素
        输入："二甲双胍 vs 胰岛素治疗 2 型糖尿病的有效性和安全性比较"
        输出：{
            "P": "2 型糖尿病患者",
            "I": "二甲双胍",
            "C": "胰岛素",
            "O": ["有效性", "安全性"]
        }
        """
        # 1. 使用规则模板匹配
        patterns = {
            "P": r"(\d+[型型]糖尿病 | 高血压 | 癌症 | 患者)",
            "I": r"(二甲双胍 | 胰岛素 | 化疗 | 手术)",
            "C": r"vs|与|对比|比较",
            "O": r"(有效性 | 安全性 | 生存率 | 死亡率)"
        }
        
        # 2. 使用 ML 模型增强
        # ... 调用微调后的 RoBERTa 模型进行序列标注
        
        return {"P": pop, "I": interven, "C": compar, "O": outcomes}
```

**多库并行检索**：
- **技术方案**：异步并发 + 适配器模式
- **API 接入**：
```python
import aiohttp
from typing import List, Dict

class PubMedAdapter:
    """PubMed API 适配器"""
    BASE_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
    
    async def search(self, query: str, max_results: int = 100) -> List[Dict]:
        async with aiohttp.ClientSession() as session:
            params = {
                "db": "pubmed",
                "term": query,
                "retmax": max_results,
                "usehistory": "y",
                "sort": "relevance"
            }
            async with session.get(self.BASE_URL, params=params) as resp:
                data = await resp.text()
                # 解析 XML 返回的文献列表
                return self.parse_xml(data)

class CNKIAdapter:
    """CNKI API 适配器"""
    BASE_URL = "https://www.cnki.net/api"
    
    async def search(self, query: str, max_results: int = 100) -> List[Dict]:
        # CNKI 需要鉴权，使用 API Key
        headers = {"Authorization": f"Bearer {self.api_key}"}
        params = {"q": query, "size": max_results}
        # ... 实现略
```

**向量去重（Milvus）**：
- **技术方案**：Sentence-BERT 生成向量 + Milvus 向量数据库相似性搜索
- **实现方法**：
```python
from sentence_transformers import SentenceTransformer
from pymilvus import connections, Collection, FieldSchema, CollectionSchema, DataType

class DuplicateDetector:
    def __init__(self):
        self.model = SentenceTransformer('shibing624/text2vec-base-chinese')
        connections.connect("default", host="localhost", port="19530")
        self.collection = Collection("research_papers")
    
    def generate_embedding(self, text: str) -> List[float]:
        """生成文本向量 (768 维)"""
        return self.model.encode(text).tolist()
    
    def find_duplicates(self, papers: List[Dict], threshold: float = 0.85) -> List[Dict]:
        """
        检测相似文献
        返回：去重后的文献列表
        """
        unique_papers = []
        for paper in papers:
            # 生成摘要向量
            embedding = self.generate_embedding(paper['abstract'])
            
            # Milvus 相似性搜索
            search_params = {
                "metric_type": "COSINE",
                "params": {"radius": 1 - threshold}
            }
            hits = self.collection.search(
                data=[embedding],
                param=search_params,
                limit=1
            )
            
            # 如果不相似，加入结果
            if not hits or hits[0][0].distance > threshold:
                unique_papers.append(paper)
                # 插入 Milvus
                self.collection.insert([paper['id'], embedding])
        
        return unique_papers
```

**相关性排序（BM25）**：
- **技术方案**：Apache Lucene BM25 算法
```python
from rank_bm25 import BM25Okapi

class RelevanceRanker:
    def __init__(self, documents: List[str]):
        # 分词
        tokenized_docs = [doc.split() for doc in documents]
        self.bm25 = BM25Okapi(tokenized_docs)
    
    def rank(self, query: str, top_k: int = 20) -> List[int]:
        """返回 Top-K 相关文档的索引"""
        tokenized_query = query.split()
        scores = self.bm25.get_scores(tokenized_query)
        return sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:top_k]
```

#### 1.2.3 API 设计

**REST API**：

```python
# FastAPI 实现
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import Optional

app = FastAPI()

class LiteratureSearchRequest(BaseModel):
    query: str
    database: Optional[List[str]] = ["pubmed", "cnki", "wanfang"]
    max_results: int = 20
    date_range: Optional[tuple] = None  # (start_date, end_date)
    include_fulltext: bool = False

class LiteratureSearchResponse(BaseModel):
    total_count: int
    unique_count: int
    papers: List[Dict]
    prisma_flow: Optional[Dict] = None  # PRISMA 流程图数据

@app.post("/api/v1/literature/search")
async def search_literature(req: LiteratureSearchRequest):
    # 1. 提取 PICO
    pico = pico_extractor.extract_pico(req.query)
    
    # 2. 构建查询
    query = build_query(pico, req.database)
    
    # 3. 并行检索
    results = await asyncio.gather(
        pubmed_adapter.search(query),
        cnki_adapter.search(query),
        wanfang_adapter.search(query)
    )
    
    # 4. 去重
    unique_papers = duplicate_detector.find_duplicates(
        merge_results(results), threshold=0.85
    )
    
    # 5. 排序
    ranked_indices = relevance_ranker.rank(req.query, top_k=req.max_results)
    ranked_papers = [unique_papers[i] for i in ranked_indices]
    
    # 6. 生成 PRISMA 流程图
    prisma = generate_prisma_flow(len(results[0]), len(unique_papers))
    
    return LiteratureSearchResponse(
        total_count=sum(len(r) for r in results),
        unique_count=len(unique_papers),
        papers=ranked_papers,
        prisma_flow=prisma
    )
```

#### 1.2.4 工作量分解

| 任务 | 技术要点 |
|------|---------|
| PICO 提取模块 | 规则模板 + RoBERTa 微调模型集成 |
| 多库适配器开发 | PubMed/CNKI/Wanfang API 对接 |
| 向量去重引擎 | Milvus 部署 + Sentence-BERT 集成 |
| 相关性排序 | BM25 算法实现 + 混合排序策略 |
| API 接口 + 测试 | FastAPI + pytest + Postman |

---

### 1.3 依赖与资源

- **开源模型**：Sentence-BERT、RoBERTa、BM25
- **向量数据库**：Milvus（轻量版可单机部署）
- **API 服务**：PubMed（免费）、CNKI/Wanfang（需要机构订阅）
- **计算资源**：GPU（模型推理）、CPU（检索处理）

---

## 2. 论文阅读理解（R005）

### 2.1 功能说明

**场景**：用户上传 PDF 论文或提供 DOI，系统自动提取核心内容，生成结构化摘要（研究背景、方法、结果、结论、局限性）。

**用户故事**：
- 作为忙碌的医生，我希望快速了解一篇论文的核心发现，无需阅读全文
- 作为研究者，我希望从多论文中提取共同结论和矛盾点
- 作为学生，我希望获得论文的详细解读和关键数据表

### 2.2 技术实现

#### 2.2.1 架构图

```
┌─────────────────────────────────────────────────────────────────┐
│                      论文阅读理解模块                            │
├─────────────────────────────────────────────────────────────────┤
│  输入 (PDF/DOI/URL)                                              │
│         ↓                                                       │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────┐      │
│  │ PDF 解析      │    │ DOI 解析      │    │ 全文获取      │      │
│  │ PyPDF2/pdfplumber │ │ Crossref API │  │ 代理下载      │      │
│  └──────────────┘    └──────────────┘    └──────────────┘      │
│         ↓                                                       │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────┐      │
│  │ 章节分割      │    │ 表格/图片提取 │    │ 公式识别      │      │
│  │ 标题检测      │    │ Tabula       │    │ Mathpix API  │      │
│  │ Markdown 转换  │    │ OCR          │    │              │      │
│  └──────────────┘    └──────────────┘    └──────────────┘      │
│         ↓                                                       │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │              RAG 信息检索引擎                              │    │
│  │  ┌──────────────┐    ┌──────────────┐    ┌─────────┐   │    │
│  │  │ 向量切片      │    │ 语义检索      │    │ 上下文  │   │    │
│  │  │ embedding    │    │ Milvus       │    │ 拼接    │   │    │
│  │  └──────────────┘    └──────────────┘    └────┬────┘   │    │
│  └────────────────────────────────────────────────┼───────┘    │
│                                                  ↓              │
│  ┌─────────────────────────────────────────────────────────┐    │
│  │              LLM 生成引擎 (7B/70B)                        │    │
│  │  - 背景 (Background)     - 方法 (Methods)                │    │
│  │  - 结果 (Results)        - 结论 (Conclusion)             │    │
│  │  - 局限性 (Limitations)  - 关键数据表                    │    │
│  └─────────────────────────────���───────────────────────────┘    │
└─────────────────────────────────────────────────────────────────┘
```

#### 2.2.2 核心技术

**PDF 解析**：
```python
import pdfplumber
from typing import List, Dict

class PDFParser:
    def __init__(self):
        self.section_patterns = {
            'abstract': r'(?:摘要 | abstract|概要)',
            'introduction': r'(?:引言 | introduction|背景)',
            'methods': r'(?:方法 | methods| methodology)',
            'results': r'(?:结果 | results| findings)',
            'discussion': r'(?:讨论 | discussion)',
            'conclusion': r'(?:结论 | conclusion)'
        }
    
    def parse(self, pdf_path: str) -> Dict:
        """解析 PDF 文档"""
        with pdfplumber.open(pdf_path) as pdf:
            # 1. 提取全文文本
            full_text = '\n'.join([page.extract_text() or '' for page in pdf.pages])
            
            # 2. 分割章节
            sections = self.split_by_sections(full_text)
            
            # 3. 提取表格
            tables = self.extract_tables(pdf)
            
            return {
                'full_text': full_text,
                'sections': sections,
                'tables': tables,
                'num_pages': len(pdf.pages)
            }
    
    def split_by_sections(self, text: str) -> Dict[str, str]:
        """根据章节标题分割文本"""
        sections = {}
        for section_name, pattern in self.section_patterns.items():
            # 使用正则表达式分割
            import re
            matches = re.findall(
                rf'{pattern}.*?(?={list(self.section_patterns.values())[-1]}|$)',
                text,
                re.DOTALL | re.IGNORECASE
            )
            if matches:
                sections[section_name] = matches[-1].strip()
        
        return sections
```

**DOI 解析与全文获取**：
```python
import requests

class DOIResolver:
    BASE_URL = "https://api.crossref.org/works/"
    
    def resolve(self, doi: str) -> Dict:
        """
        解析 DOI 获取元数据
        示例：10.1056/NEJMoa2200347
        """
        response = requests.get(f"{self.BASE_URL}{doi}")
        data = response.json()['message']
        
        return {
            'title': data['title'][0],
            'authors': [a['family'] + ', ' + a['given'] for a in data['author']],
            'journal': data['container-title'][0],
            'year': data['published-print']['date-parts'][0][0],
            'doi': doi,
            'pdf_url': self.find_pdf_url(doi)
        }
    
    def find_pdf_url(self, doi: str) -> str:
        """查找 PDF 链接"""
        # 尝试常见存储库
        repositories = [
            f"https://www.ncbi.nlm.nih.gov/pmc/articles/{doi}/",
            f"https://www.sciencedirect.com/science/article/pii/{doi}",
            # ... 其他存储库
        ]
        
        for url in repositories:
            try:
                response = requests.head(url, timeout=5)
                if response.status_code == 200:
                    return url
            except:
                continue
        
        return None
```

**RAG 信息检索**：
```python
from langchain.text_splitter import Recu rsiveCharacterTextSplitter
from langchain.embeddings import HuggingFaceEmbeddings
from langchain.vectorstores import Milvus

class PaperRAG:
    def __init__(self):
        self.embeddings = HuggingFaceEmbeddings(
            model_name='shibing624/text2vec-base-chinese'
        )
        self.text_splitter = RecursiveCharacterTextSplitter(
            chunk_size=500,
            chunk_overlap=50,
            separators=['\n\n', '\n', '. ', '。 ', '']
        )
    
    def process_paper(self, paper_text: str, pdf_path: str):
        """处理论文并建立向量索引"""
        # 1. 分块
        chunks = self.text_splitter.split_text(paper_text)
        
        # 2. 生成向量
        embeddings = self.embeddings.embed_documents(chunks)
        
        # 3. 存入 Milvus
        # ... 使用与去重模块相同的 Milvus 实例
        
        return len(chunks)
    
    def retrieve(self, query: str, k: int = 3) -> List[str]:
        """检索相关文本块"""
        # Milvus 相似性搜索
        # ... 实现略
        
        return relevant_chunks
```

**LLM 生成结构化摘要**：
```python
from langchain.chains import LLMChain
from langchain.prompts import PromptTemplate

class AbstractGenerator:
    def __init__(self, model_name: str = "Qwen/Qwen2.5-72B-Instruct"):
        self.llm = ChatOpenAI(
            model=model_name,
            temperature=0.3,
            max_tokens=2000
        )
    
    def generate(self, paper_content: Dict, retrieved_chunks: List[str]) -> Dict:
        """生成结构化摘要"""
        
        # 构建 Prompt
        prompt = PromptTemplate(
            input_variables=["background", "methods", "results", "discussion", "chunks"],
            template="""
            请根据以下论文内容，生成结构化的英文摘要：

            论文背景：{background}
            研究方法：{methods}
            研究结果：{results}
            讨论与结论：{discussion}

            补充信息（从全文检索）：{chunks}

            请按以下格式输出：
            1. **背景**：用 1-2 句话说明研究背景
            2. **方法**：说明研究设计、样本、主要方法
            3. **结果**：列出主要统计结果（包括效应量、P 值）
            4. **结论**：总结核心结论
            5. **局限性**：指出研究局限
            6. **关键数据表**：用 Markdown 表格列出关键数据

            要求：简洁、准确、专业，适合医生快速阅读
            """
        )
        
        chain = LLMChain(llm=self.llm, prompt=prompt)
        
        return chain.run(
            background=paper_content.get('abstract', ''),
            methods=paper_content.get('methods', ''),
            results=paper_content.get('results', ''),
            discussion=paper_content.get('discussion', ''),
            chunks="\n\n".join(retrieved_chunks)
        )
```

#### 2.2.3 工作量分解

| 任务 | 技术要点 |
|------|---------|
| PDF 解析 + 章节分割 | pdfplumber + 正则表达式 |
| DOI 解析 + 全文获取 | Crossref API + 代理策略 |
| RAG 引擎集成 | LangChain + Milvus |
| LLM 提示工程 | 结构化摘要 Prompt 调优 |
| API 接口 + 测试 | FastAPI + 单元测试 |

---

## 3. 多论文对比（R006）

### 3.1 功能说明

**场景**：用户选择 3-10 篇论文，系统自动对比研究设计、样本特征、干预措施、结果指标，生成对比表格和综合结论。

**用户故事**：
- 作为研究者，我希望快速对比多篇文献的异同点
- 作为临床医生，我希望了解不同治疗方案的证据等级
- 作为学术编辑，我希望识别研究间的矛盾和一致性

### 3.2 技术实现

#### 3.2.1 核心算法

**标准化字段提取**：
```python
class MultiPaperComparator:
    def __init__(self):
        self.schema = {
            'study_design': ['RCT', '队列研究', '病例对照', '横断面', '系统评价'],
            'population': ['年龄', '性别', '纳入标准', '排除标准'],
            'intervention': ['干预措施', '剂量', '持续时间'],
            'comparison': ['对照组', '安慰剂', '标准治疗'],
            'outcomes': ['主要终点', '次要终点', '随访时间'],
            'results': ['效应量', '置信区间', 'P 值', '样本量']
        }
    
    def extract_features(self, papers: List[Dict]) -> Dict:
        """
        从每篇论文提取标准化特征
        """
        extracted = {}
        for paper in papers:
            paper_id = paper['doi']
            
            # 使用 LLM 提取结构化字段
            features = self.llm_extract(paper)
            
            # 归一化值（同义词映射）
            normalized = self.normalize_features(features)
            
            extracted[paper_id] = normalized
        
        return extracted
    
    def generate_comparison_table(self, extracted: Dict) -> Dict:
        """生成对比表格"""
        table = {
            'headers': ['研究', '设计', '样本量', '干预', '对照', '主要结果', '效应量'],
            'rows': []
        }
        
        for paper_id, features in extracted.items():
            row = [
                paper_id,
                features.get('study_design', 'N/A'),
                features.get('sample_size', 'N/A'),
                features.get('intervention', 'N/A'),
                features.get('comparison', 'N/A'),
                features.get('primary_outcome', 'N/A'),
                features.get('effect_size', 'N/A')
            ]
            table['rows'].append(row)
        
        return table
```

#### 3.2.2 工作量分解

包含复杂的对比算法、可视化、综合结论生成

---

## 4. 研究方案设计（R007）

### 4.1 功能说明

**场景**：用户输入研究想法，系统自动生成完整的研究方案草案，包括背景、假设、方法、样本量、统计计划。

### 4.2 技术实现

**方案生成引擎**：
```python
class ProtocolGenerator:
    def generate(self, research_idea: str, specialty: str) -> Dict:
        """
        生成完整研究方案
        """
        prompt = f"""
        请为{specialty}领域的设计一项研究，研究主题是：{research_idea}
        
        生成完整的研究方案，包括：
        1. 研究标题
        2. 背景与意义（引用 3-5 篇关键文献）
        3. 研究假设
        4. 研究设计（类型、伦理考虑）
        5. 研究对象（纳入/排除标准）
        6. 样本量计算依据
        7. 干预措施
        8. 结果指标（主要/次要）
        9. 统计方法
        10. 时间计划
        11. 预算估算
        12. 局限性与伦理风险
        """
        
        # 调用 70B 大模型生成
        return self.llm.generate(prompt)
```

---

## 5. 样本量计算（R008）

### 5.1 功能说明

**场景**：用户选择研究设计类型（两组均值比较、两组率比较、生存分析等），输入参数，系统自动计算所需样本量。

### 5.2 技术实现

**统计计算引擎**：
```python
import statsmodels.api as sm
from statsmodels.stats.power import TTestPower, ztest_power

class SampleSizeCalculator:
    def calculate_two_means(self, alpha: float = 0.05, 
                           power: float = 0.80,
                           effect_size: float = 0.5) -> int:
        """
        两组独立样本均值比较的样本量计算
        effect_size: Cohen's d
        """
        power_analysis = TTestPower()
        n = power_analysis.solve_power(
            effect_size=effect_size,
            alpha=alpha,
            power=power,
            alternative='two-sided'
        )
        return int(np.ceil(n))
    
    def calculate_two_proportions(self, p1: float, p2: float,
                                  alpha: float = 0.05,
                                  power: float = 0.80) -> int:
        """
        两组率比较的样本量计算
        """
        from statsmodels.stats.proportion import power_proportions_2indep
        
        n = power_proportions_2indep(
            value=p1,
            ratio=1.0,
            power=power,
            alpha=alpha,
            alternative='two-sided'
        )
        return int(np.ceil(n))
```

---

## 6. 课题标书撰写（R009）

### 6.1 功能说明

**场景**：基于研究方案，系统自动生成符合国家自然科学基金等格式要求的标书草案。

### 6.2 技术实现

**模板引擎**：
```python
class ProposalWriter:
    def write(self, protocol: Dict, template: str) -> str:
        """
        根据模板生成标书
        支持：国自然、省部级、校级基金等模板
        """
        # Jinja2 模板渲染
        from jinja2 import Template
        
        template_content = self.get_template(template)
        t = Template(template_content)
        
        return t.render(**protocol)
```

---

## 7. eCRF 设计工具（R013）

### 7.1 功能说明

**场景**：用户通过可视化界面设计电子病例报告表（eCRF），系统自动生成数据字典和录入界面。

### 7.2 技术实现

**可视化编辑器**：
- 前端：React + Formily（表单引擎）
- 后端：JSON Schema 存储 eCRF 定义
- 导出：CDISC ODML 格式

---

## 8. 临床数据管理平台（R014）

### 8.1 功能说明

**场景**：提供临床研究数据的录入、质控、追踪、锁定全流程管理。

### 8.2 技术实现

**数据引擎**：
- 数据库：PostgreSQL（结构化数据）+ MongoDB（非结构化）
- 数据质控：规则引擎 + 异常检测
- 审计追踪：不可变日志

---

## 9. SAP 统计计划生成（R015）

### 9.1 功能说明

**场景**：基于研究方案自动生成统计分析报告（SAP）草案。

### 9.2 技术实现

**模板 + LLM**：CDISC 标准模板 + 智能填充

---

## 10. CSR 报告生成（R016）

### 10.1 功能说明

**场景**：统计分析完成后自动生成临床总结报告（CSR）。

### 10.2 技术实现

**报告引擎**：
- Python + WeasyPrint（PDF 生成）
- 图表：Plotly/Matplotlib
- 模板：ICH E3 标准

---

## 11. Hook+Loop 架构（核心引擎）

### 11.1 技术实现

#### 11.1.1 事件总线（Kafka）

```python
from kafka import KafkaProducer
import json

class EventBus:
    def __init__(self):
        self.producer = KafkaProducer(
            bootstrap_servers=['localhost:9092'],
            value_serializer=lambda v: json.dumps(v).encode('utf-8')
        )
    
    async def publish(self, event_type: str, payload: Dict):
        """发布事件"""
        event = {
            "type": event_type,
            "timestamp": datetime.now().isoformat(),
            "payload": payload
        }
        await self.producer.send('research-events', event)
```

#### 11.1.2 Loop 引擎

```python
class LoopAgent:
    async def execute(self, event: Dict):
        """执行 Loop 循环"""
        # 1. 感知
        context = await self.perceive(event)
        
        # 2. 推理
        reasoning = await self.reason(context)
        
        # 3. 决策
        decision = await self.decide(reasoning)
        
        # 4. 执行
        result = await self.act(decision)
        
        # 5. 反馈
        await self.feedback(result)
        
        return result
```

---

## 12. 交付内容与交付标准

### 12.1 交付物清单

#### 12.1.1 代码交付

| 序号 | 交付物 | 格式 | 说明 | 验收标准 |
|------|--------|------|------|---------|
| 1 | 后端服务源码 | Git 仓库 + Dockerfile | FastAPI 服务代码 | 可本地启动，单元测试覆盖率≥80% |
| 2 | 前端源码 | Git 仓库 + package.json | React + TypeScript | 可本地开发，TypeScript 零错误 |
| 3 | 数据库脚本 | SQL 文件 | Schema + 初始化数据 | 可在 PostgreSQL 中完整执行 |
| 4 | 向量数据库脚本 | Python 脚本 | Milvus Collection 定义 | 可在 Milvus 中成功创建 |
| 5 | API 文档 | Swagger/OpenAPI YAML | 所有接口定义 | 与代码实现 100% 一致 |
| 6 | 部署脚本 | Docker Compose/K8s YAML | 一键部署 | 可在测试环境成功部署 |

#### 12.1.2 文档交付

| 序号 | 交付物 | 格式 | 说明 | 验收标准 |
|------|--------|------|------|---------|
| 1 | 技术架构文档 | PDF/Markdown | 系统架构、模块设计 | 架构清晰，可指导开发 |
| 2 | API 接口文档 | HTML（Swagger UI） | 所有接口说明 | 包含请求/响应示例 |
| 3 | 数据库设计文档 | PDF | ER 图、表结构说明 | 与数据库脚本一致 |
| 4 | 部署运维手册 | Markdown | 部署步骤、监控配置 | 可独立运维 |
| 5 | 用户手册 | PDF/在线 | 功能使用指南 | 用户可独立使用 |
| 6 | 测试报告 | PDF | 单元测试/集成测试/压力测试 | 测试通过率 100% |

#### 12.1.3 模型交付

| 序号 | 交付物 | 格式 | 说明 | 验收标准 |
|------|--------|------|------|---------|
| 1 | PICO 提取模型 | ONNX/Pickle | 微调后的 RoBERTa 模型 | F1 分数≥0.85 |
| 2 | Embedding 模型 | Sentence-BERT 文件 | 文本向量化模型 | 相似度计算准确 |
| 3 | 提示词模板库 | JSON/YAML | 所有 LLM 提示词 | 可在线编辑优化 |

#### 12.1.4 测试交付

| 序号 | 交付物 | 格式 | 说明 | 验收标准 |
|------|--------|------|------|---------|
| 1 | 单元测试代码 | Python pytest | 所有核心功能 | 覆盖率≥80% |
| 2 | 集成测试用例 | Python/Postman | 接口联调测试 | 所有接口测试通过 |
| 3 | 压力测试报告 | PDF/CSV | QPS、延迟、错误率 | 支持 100 QPS，P99<2s |
| 4 | 安全测试报告 | PDF | 漏洞扫描结果 | 无高危漏洞 |

---

### 12.2 功能模块交付标准

#### 12.2.1 文献检索与去重（R004）

**交付内容**：
- [ ] PICO 提取 API（支持 PubMed/CNKI/Wanfang）
- [ ] 向量去重引擎（Milvus 集成）
- [ ] PRISMA 流程图生成器
- [ ] API 接口文档

**验收标准**：
| 指标 | 标准 | 测试方法 |
|------|------|---------|
| **PICO 提取准确率** | ≥85% | 人工标注 100 条查询测试 |
| **去重准确率** | ≥90% | 已知重复文献集测试 |
| **检索响应时间** | P95<3s | 100 条并发请求测试 |
| **检索结果相关性** | Top-20 中≥15 篇相关 | 人工评估 |
| **支持数据库数量** | ≥3 个（PubMed/CNKI/Wanfang） | 功能测试 |
| **PRISMA 流程图生成** | 自动 PDF 生成 | 导出验证 |

**交付物**：
- `src/modules/literature_search/`：模块源码
- `tests/test_literature_search.py`：测试用例
- `api/literature_search.yaml`：API 定义

#### 12.2.2 论文阅读理解（R005）

**交付内容**：
- [ ] PDF 解析引擎（支持中文 PDF）
- [ ] DOI 解析器（Crossref API）
- [ ] RAG 检索引擎
- [ ] 结构化摘要生成器

**验收标准**：
| 指标 | 标准 | 测试方法 |
|------|------|---------|
| **PDF 解析准确率** | ≥95%（中文） | 随机 100 篇论文测试 |
| **DOI 解析��功率** | ≥90% | 100 个 DOI 测试 |
| **摘要质量评分** | ≥4/5 分 | 医生盲测 50 篇 |
| **关键数据提取** | 准确率≥85% | 表格/数据对比验证 |
| **响应时间** | P95<5s/篇 | 10 篇并发测试 |
| **支持格式** | PDF/DOI/URL | 功能测试 |

**交付物**：
- `src/modules/paper_reading/`：模块源码
- `tests/test_paper_reading.py`：测试用例
- `prompts/abstract_generation.txt`：提示词模板

#### 12.2.3 多论文对比（R006）

**交付内容**：
- [ ] 标准化字段提取器
- [ ] 对比表格生成器
- [ ] 综合结论生成器
- [ ] 可视化组件（React）

**验收标准**：
| 指标 | 标准 | 测试方法 |
|------|------|---------|
| **字段提取准确率** | ≥85% | 10 篇论文对比验证 |
| **对比表格完整性** | 100% 字段 | 人工检查 |
| **结论准确性** | ≥80% | 专家评估 |
| **支持论文数量** | 3-10 篇 | 边界测试 |
| **表格导出** | Excel/CSV/PDF | 导出验证 |

**交付物**：
- `src/modules/paper_comparison/`：模块源码
- `src/components/ComparisonTable.jsx`：前端组件
- `tests/test_paper_comparison.py`：测试用例

#### 12.2.4 研究方案设计（R007）

**交付内容**：
- [ ] 方案生成引擎（70B LLM）
- [ ] 学科模板库（内科/外科/公卫等）
- [ ] 方案编辑器（富文本）
- [ ] 文献引用生成器

**验收标准**：
| 指标 | 标准 | 测试方法 |
|------|------|---------|
| **方案完整性** | 12 项齐全 | 人工检查 |
| **方案可用性** | ≥70% 可直接使用 | 医生评审 20 份 |
| **文献引用准确率** | ≥90% | 引用验证 |
| **生成时间** | <30 秒/份 | 性能测试 |
| **学科覆盖** | ≥5 个主要学科 | 功能测试 |

**交付物**：
- `src/modules/protocol_generation/`：模块源码
- `templates/protocol_templates/`：学科模板
- `tests/test_protocol_generation.py`：测试用例

#### 12.2.5 样本量计算（R008）

**交付内容**：
- [ ] 统计计算引擎（statsmodels）
- [ ] 研究设计类型选择器
- [ ] 参数输入验证器
- [ ] 结果解释生成器

**验收标准**：
| 指标 | 标准 | 测试方法 |
|------|------|---------|
| **计算准确性** | 与 G*Power 一致 | 对比 50 个案例 |
| **支持设计类型** | ≥5 种（均值/率/生存/相关/ANOVA） | 功能测试 |
| **参数验证** | 错误输入友好提示 | 边界测试 |
| **结果解释** | 中文清晰说明 | 用户评估 |
| **响应时间** | <1s/次 | 性能测试 |

**交付物**：
- `src/modules/sample_size/`：模块源码
- `tests/test_sample_size.py`：测试用例（含已知答案）
- `docs/sample_size_guide.md`：使用方法

#### 12.2.6 课题标书撰写（R009）

**交付内容**：
- [ ] 标书生成引擎
- [ ] 国自然模板
- [ ] 省部级模板
- [ ] 格式自动检查器

**验收标准**：
| 指标 | 标准 | 测试方法 |
|------|------|---------|
| **格式合规性** | 100% 符合模板要求 | 人工检查 |
| **内容完整性** | 所有必填项齐全 | 自动检查 |
| **可用草案比例** | ≥60% 可直接提交 | 专家评审 |
| **生成时间** | <1 分钟/份 | 性能测试 |
| **修改次数** | 平均≤3 次 | 用户调研 |

**交付物**：
- `src/modules/proposal_writing/`：模块源码
- `templates/national_fund_template.docx`：国自然模板
- `tests/test_proposal_writing.py`：测试用例

#### 12.2.7 eCRF 设计工具（R013）

**交付内容**：
- [ ] 可视化表单编辑器（React+Formily）
- [ ] JSON Schema 存储引擎
- [ ] 数据字典自动生成器
- [ ] CDISC ODML 导出器

**验收标准**：
| 指标 | 标准 | 测试方法 |
|------|------|---------|
| **表单设计灵活性** | 支持所有常用字段类型 | 功能测试 |
| **导出兼容性** | 符合 CDISC 标准 | 导入验证 |
| **设计响应时间** | <2s/次操作 | 性能测试 |
| **协作编辑** | 支持多人同时编辑 | 并发测试 |
| **版本管理** | 支持历史版本回滚 | 功能测试 |

**交付物**：
- `src/modules/ecrf_design/`：模块源码
- `src/components/CRFEditor.jsx`：编辑器组件
- `tests/test_ecrf_design.py`：测试用例

#### 12.2.8 临床数据管理平台（R014）

**交付内容**：
- [ ] 数据录入界面
- [ ] 数据质控规则引擎
- [ ] 审计追踪系统
- [ ] 数据锁定管理

**验收标准**：
| 指标 | 标准 | 测试方法 |
|------|------|---------|
| **数据录入效率** | ≥50 条/小时 | 用户测试 |
| **质控规则数量** | ≥20 种规则 | 功能测试 |
| **审计追踪完整性** | 100% 操作记录 | 安全检查 |
| **数据锁定安全性** | 锁定后不可修改 | 安全测试 |
| **数据导入导出** | 支持 Excel/CSV | 兼容性测试 |

**交付物**：
- `src/modules/data_management/`：模块源码
- `src/components/DataEntry.jsx`：录入界面
- `tests/test_data_management.py`：测试用例

#### 12.2.9 SAP 统计计划生成（R015）

**交付内容**：
- [ ] SAP 生成引擎
- [ ] CDISC 模板库
- [ ] 统计方法选择器
- [ ] 计划审查工具

**验收标准**：
| 指标 | 标准 | 测试方法 |
|------|------|---------|
| **SAP 完整性** | 符合 ICH E9 标准 | 专家评审 |
| **统计方法准确性** | 100% 正确 | 统计师审核 |
| **生成时间** | <30 秒/份 | 性能测试 |
| **可编辑性** | 所有段落可修改 | 用户测试 |

**交付物**：
- `src/modules/sap_generation/`：模块源码
- `templates/sap_templates/`：CDISC 模板
- `tests/test_sap_generation.py`：测试用例

#### 12.2.10 CSR 报告生成（R016）

**交付内容**：
- [ ] CSR 生成引擎
- [ ] ICH E3 模板
- [ ] 图表自动生成器
- [ ] PDF 导出器

**验收标准**：
| 指标 | 标准 | 测试方法 |
|------|------|---------|
| **报告完整性** | 符合 ICH E3 标准 | 专家评审 |
| **图表准确性** | 100% 数据正确 | 数据核对 |
| **生成时间** | <2 分钟/份 | 性能测试 |
| **PDF 质量** | 符合出版标准 | 打印测试 |

**交付物**：
- `src/modules/csr_generation/`：模块源码
- `templates/csr_templates/`：ICH E3 模板
- `tests/test_csr_generation.py`：测试用例

---

### 12.3 非功能性要求

#### 12.3.1 性能要求

| 指标 | 标准 | 测试场景 |
|------|------|---------|
| **API 响应时间** | P95<2s, P99<5s | 100 QPS 并发 |
| **向量检索延迟** | <500ms | Milvus 查询 |
| **LLM 生成延迟** | <10s/次 | 70B 模型 |
| **系统可用性** | ≥99.5% | 月度统计 |
| **数据库查询** | <100ms | 100 万数据量 |

#### 12.3.2 安全要求

| 要求 | 标准 | 验证方法 |
|------|------|---------|
| **数据加密** | TLS 1.3 + AES-256 | 安全扫描 |
| **访问控制** | RBAC + API Key | 权限测试 |
| **审计日志** | 所有操作记录 | 日志检查 |
| **数据脱敏** | PHI 自动脱敏 | 隐私测试 |
| **漏洞扫描** | 无高危漏洞 | OWASP 测试 |

#### 12.3.3 兼容性要求

| 类别 | 要求 |
|------|------|
| **浏览器** | Chrome 120+, Firefox 120+, Safari 17+ |
| **数据库** | PostgreSQL 15+ |
| **向量数据库** | Milvus 2.4+ |
| **Python** | 3.10+ |
| **Node.js** | 18+ |
| **操作系统** | Linux (Ubuntu 22.04), Windows 11, macOS 14+ |

---

### 12.4 验收流程

#### 12.4.1 阶段验收

| 阶段 | 时间窗 | 验收内容 | 交付物 |
|------|--------|---------|--------|
| **Phase 1（MVP）** | 第 2 周 | 文献检索 + 论文阅读 | 2 个模块代码 + 测试报告 |
| **Phase 2（v1.0）** | 第 10 周 | R004-R009 核心功能 | 6 个模块代码 + 集成测试 |
| **Phase 3（完整版）** | 第 14 周 | 全 11 模块 + 部署 | 全部交付物 |

#### 12.4.2 验收标准

**通过标准**（需同时满足）：
1. ✅ 所有功能测试通过率 100%
2. ✅ 性能指标达到要求（P95<2s）
3. ✅ 安全扫描无高危漏洞
4. ✅ 文档完整性 100%
5. ✅ 用户验收测试通过率≥90%

**有条件通过**：
- 关键功能完成，非关键功能有替代方案
- 性能略低于标准但有优化计划
- 需要产品负责人特批

**不通过**：
- 核心功能缺失
- 严重 Bug 未修复
- 安全漏洞未解决
- 文档不完整

---

### 12.5 交付清单（总览）

```
交付物总清单/
├── 代码/
│   ├── backend/                      # FastAPI 后端
│   │   ├── src/
│   │   │   ├── modules/              # 11 个功能模块
│   │   │   │   ├── literature_search/
│   │   │   │   ├── paper_reading/
│   │   │   │   ├── paper_comparison/
│   │   │   │   ├── protocol_generation/
│   │   │   │   ├── sample_size/
│   │   │   │   ├── proposal_writing/
│   │   │   │   ├── ecrf_design/
│   │   │   │   ├── data_management/
│   │   │   │   ├── sap_generation/
│   │   │   │   └── csr_generation/
│   │   │   ├── core/                 # Hook+Loop 核心引擎
│   │   │   └── tests/
│   │   ├── Dockerfile
│   │   └── requirements.txt
│   │
│   ├── frontend/                     # React ���端
│   │   ├── src/
│   │   │   ├── components/           # UI 组件
│   │   │   ├── pages/                # 页面
│   │   │   └── hooks/                # 自定义 hooks
│   │   ├── Dockerfile
│   │   └── package.json
│   │
│   ├── database/
│   │   ├── schema.sql                # 数据库结构
│   │   └── seed.sql                  # 初始化数据
│   │
│   └── milvus/
│       └── collection_definition.py  # 向量数据库定义
│
├── 文档/
│   ├── 技术架构/
│   │   ├── system_architecture.md    # 系统架构
│   │   ├── api_documentation.yaml    # OpenAPI 3.0
│   │   └── database_design.md        # 数据库设计
│   │
│   ├── 部署运维/
│   │   ├── deployment_guide.md       # 部署指南
│   │   ├── monitoring_config.yaml    # 监控配置
│   │   └── backup_restore.md         # 备份恢复
│   │
│   └── 用户手册/
│       ├── user_manual.pdf           # 完整使用手册
│       └── quick_start.md            # 快速入门
│
├── 测试/
│   ├── unit_tests/                   # 单元测试
│   ├── integration_tests/            # 集成测试
│   ├── performance_tests/            # 性能测试
│   └── test_reports/                 # 测试报告
│
├── 模型/
│   ├── pico_extractor.onnx           # PICO 提取模型
│   ├── embedding_model/              # 向量化模型
│   └── prompts/                      # 提示词模板库
│
└── 交付说明/
    ├── delivery_checklist.md         # 验收清单
    └── handover_guide.md             # 交接指南
```

---

## ✅ 行动清单

| # | 行动 | 负责方 | 时间窗 |
|---|------|--------|--------|
| 1 | 搭建基础架构（FastAPI + PostgreSQL + Milvus） | 后端团队 | 第 1 周 |
| 2 | 实现文献检索模块（R004） | AI 团队 | 第 2 周 |
| 3 | 实现论文阅读模块（R005） | AI 团队 | 第 3 周 |
| 4 | 实现多论文对比模块（R006） | AI 团队 | 第 4 周 |
| 5 | 实现研究设计核心模块（R007-R009） | AI+ 医学顾问 | 第 5-10 周 |
| 6 | 实现数据管理模块（R013-R016） | 全团队 | 第 11-14 周 |
| 7 | 完成全部测试与文档 | QA+ 技术写作 | 第 13-14 周 |
| 8 | 用户验收测试（UAT） | 产品 + 用户 | 第 14 周 | |

---

## ⚠️ 待确认 / 假设 / Non-goals

- **待确认**：
  - CNKI/Wanfang API 权限获取
  - 医学顾问可用性（每周 10 小时）
  - GPU 服务器预算

- **假设**：
  - 团队有 2 名 AI 工程师 +1 名后端 +1 名前端
  - 可使用开源 LLM（Qwen2.5、ChatGLM3）
  - 文献数据库可通过机构账号访问

- **Non-goals**：
  - 不开发 PDF 编辑功能（只读）
  - 不做论文发表（仅提供辅助工具）
  - 不替代统计软件（SAS/SPSS），仅生成计划

---

## 📚 数据来源 & 技术参考

- **统计方法**：《Designing Clinical Research》（Friedman et al.）
- **CDISC 标准**：https://www.cdisc.org/
- **PRISMA 指南**：https://www.prisma-statement.org/
- **开源模型**：Qwen2.5、ChatGLM3、Sentence-BERT
- **技术文档**：LangChain、FastAPI、Milvus 官方文档

---

> 本报告由产品战略团队 AI 协作生成，技术实现请由架构师和开发团队审定。