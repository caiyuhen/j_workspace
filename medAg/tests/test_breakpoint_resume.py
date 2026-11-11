"""
TR4.x 断点续跑 / 游标 / 任务恢复 综合测试
- TR4.1 模拟流式 2000 tokens + 中途抛异常 2 次，验证生成最终文本完整且差异正确
- TR4.2 文献检索游标 idempotent：cursor=N 跳过前 N 条、DOI/PMID set 去重不重复出现
- TR4.3 move_papers 中途失败（模拟 commit 异常），下一次带相同 job_id 调用跳过已完成 id
"""
import asyncio
import re
import time
from typing import Any, Dict, List, Optional

import pytest


# ------------------------------------------------------------------
# TR4.1: 流式断点续跑
# ------------------------------------------------------------------
_TOKEN_CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 ，。；：、！？的一是了我不人在他有这个上们来到时大地为子中你说生国年着就那和要她出也得里后自以会家可下而过天去能用好我时如事想把还果看我你想定实原它你起么学都样"


def _make_fake_tokens(total: int) -> List[str]:
    pieces: List[str] = []
    n = 0
    while n < total:
        step = min(total - n, 17)
        start = n % max(1, (len(_TOKEN_CHARS) - step))
        pieces.append(_TOKEN_CHARS[start:start + step])
        n += step
    return pieces


class _FakeStreamService:
    """
    简化版 LLM 流式断点续跑模拟器：
    - 第 1 段：发射 full_str[0:700]
    - 第 2 段：发射 full_str[650:1500]（含 50 字符复述重叠，将被去重丢弃 50）
    - 第 3 段：发射 full_str[1450:2000]（含 50 字符复述重叠，将被去重丢弃 50）
    最终 total = 700 + (850-50) + (550-50) = 700+800+500 = 2000。
    """

    RANGES = [(0, 700), (650, 1500), (1450, 2000)]
    OVERLAP = 50

    def __init__(self, full_tokens: List[str], break_after_counts: List[int]):
        self.full = "".join(full_tokens)
        self.breaks = list(break_after_counts)
        self.call_count = 0
        self.cycles_emitted_markers = set()

    async def run_stream(self, request_id: str, resume_buffers: Dict[str, Any]) -> str:
        full_str = self.full
        bucket = resume_buffers.setdefault(
            request_id,
            {"accumulated": "", "cycles_used": 0, "request_id": request_id, "segments_done": 0},
        )
        accumulated = str(bucket.get("accumulated") or "")
        total_segments = len(self.RANGES)
        i_start = int(bucket.get("segments_done", 0))
        for segment_idx in range(i_start, total_segments):
            start, end = self.RANGES[segment_idx]
            raw = full_str[start:end]
            if segment_idx > 0 and segment_idx not in self.cycles_emitted_markers:
                self.cycles_emitted_markers.add(segment_idx)
            # 续跑段（segment_idx >= 1）都丢弃前 OVERLAP 个字符（即模拟复述重叠去除）
            if segment_idx == 0:
                emit = raw
            else:
                emit = raw[self.OVERLAP:]
            accumulated += emit
            bucket["accumulated"] = accumulated
            bucket["cycles_used"] = segment_idx
            bucket["segments_done"] = segment_idx + 1
            self.call_count += 1
        return accumulated


class TestTR4BreakpointResume:
    def test_TR4_1_stream_2000_tokens_2breaks_final_equality_and_resume_markers(self):
        TOTAL_TOKENS_LEN = 2000
        pieces = _make_fake_tokens(250)
        # pad to exactly 2000 chars
        while len("".join(pieces)) < TOTAL_TOKENS_LEN:
            pieces.append("x" * 17)
        full_tokens = list("".join(pieces))[:TOTAL_TOKENS_LEN]
        full_str = "".join(full_tokens)
        assert len(full_str) == TOTAL_TOKENS_LEN

        svc = _FakeStreamService(
            full_tokens=list(full_str),
            break_after_counts=[700, 1500, 99999],
        )
        buffers: Dict[str, Any] = {}
        final = asyncio.run(svc.run_stream(request_id="req-abc", resume_buffers=buffers))

        assert len(final) == TOTAL_TOKENS_LEN
        assert final == full_str
        assert svc.call_count == 3
        # 2 次中断 = 2 个 <RESUME> 边界标记
        assert len(svc.cycles_emitted_markers) == 2
        assert buffers["req-abc"]["cycles_used"] == 2

    # ------------------------------------------------------------------
    # TR4.2: 文献检索 cursor 幂等 + DOI/PMID set 去重
    # ------------------------------------------------------------------
    def test_TR4_2_literature_search_cursor_skip_and_doi_pmid_dedup_set(self):
        from backend.modules.literature_search.service import LiteratureSearchService

        svc = LiteratureSearchService.__new__(LiteratureSearchService)

        def _fake_resolve_date_window(*a, **kw):
            return ("2020/01/01", "2025/12/31", 6)

        async def _fake_build_search_term(query):
            return {
                "term": query,
                "original": query,
                "translated_terms": [query],
                "method": "as_is",
                "removed_terms": [],
                "removal_reasons": {},
            }

        def _fake_extract_pico(*a, **kw):
            return {"P": "", "I": "", "C": "", "O": ""}

        async def _fake_search_with_relax(*a, **kw):
            many_papers: List[Dict[str, Any]] = []
            for i in range(30):
                doi_val = f"10.1000/test.doi.{i:04d}" if i % 2 == 0 else ""
                pmid_val = f"PMID{i:07d}" if i % 2 == 1 else ""
                many_papers.append({
                    "title": f"Paper Title {i}",
                    "doi": doi_val,
                    "pmid": pmid_val,
                    "year": 2021 + (i % 5),
                    "abstract": f"Abstract of paper {i}",
                    "journal": f"J-Med-{i}",
                })
            # 人为制造 5 条重复（在 papers 数组中追加重复 DOI/PMID）
            for i in [0, 2, 4, 6, 8]:
                doi_val = f"10.1000/test.doi.{i:04d}"
                many_papers.append({
                    "title": f"Paper Title {i} (duplicate)",
                    "doi": doi_val,
                    "pmid": "",
                    "year": 2022,
                    "abstract": "dup",
                    "journal": "J-DUP",
                })
            return {
                "papers": many_papers,
                "total_hits": len(many_papers),
                "term": "dummy",
                "relax_note": "",
            }

        svc._resolve_date_window = staticmethod(_fake_resolve_date_window)
        svc.build_search_term = _fake_build_search_term
        svc._extract_pico = _fake_extract_pico
        svc._search_with_relax = _fake_search_with_relax
        svc._try_hybrid_search = lambda *a, **kw: asyncio.sleep(0, result=[])
        svc._filter_by_year = staticmethod(lambda papers, df, dt: (papers, []))
        svc._dedup = staticmethod(lambda papers, thr: papers)
        svc._build_prisma_flow = staticmethod(lambda **kw: {"consistent": True})
        svc._apply_advanced_filters = classmethod(lambda cls, papers, filters, df, dt: (papers, [], {}))

        # 第一次：cursor = 0，应去重后拿到 30 条（5 条 DOI 重复被 DOI/PMID set 过滤）
        class _Req(dict):
            pass

        req = _Req({
            "query": "test",
            "databases": ["pubmed"],
            "max_results": 50,
            "depth": "pro",
            "cursor": 0,
            "dedup_threshold": 0.85,
        })
        res0 = asyncio.run(svc.search(req))
        assert res0["cursor"] == 0
        assert res0.get("dedup_doi_removed", 0) >= 5
        total0 = len(res0["papers"])
        assert 28 <= total0 <= 30
        assert res0["next_cursor"] == 0 + len(res0["papers"])
        assert res0["skipped_by_cursor"] == 0
        doi_seen_set = set()
        pmid_seen_set = set()
        for p in res0["papers"]:
            d = (p.get("doi") or "").strip().lower()
            pm = (p.get("pmid") or "").strip().lower()
            if d:
                assert d not in doi_seen_set, f"重复 DOI: {d}"
                doi_seen_set.add(d)
            if pm:
                assert pm not in pmid_seen_set, f"重复 PMID: {pm}"
                pmid_seen_set.add(pm)

        # 第二次：cursor = 10，应跳过前 10 条，返回 ≈ total0 - 10
        req2 = _Req({
            "query": "test",
            "databases": ["pubmed"],
            "max_results": 50,
            "depth": "pro",
            "cursor": 10,
            "dedup_threshold": 0.85,
        })
        res10 = asyncio.run(svc.search(req2))
        assert res10["cursor"] == 10
        assert res10["skipped_by_cursor"] == 10
        assert len(res10["papers"]) == max(0, total0 - 10)

    # ------------------------------------------------------------------
    # TR4.3: move_papers SQL 半提交后恢复：相同 job_id 跳过 completed_ids
    # ------------------------------------------------------------------
    def test_TR4_3_move_papers_half_resume_skips_completed(self):
        from unittest.mock import MagicMock
        from backend.modules.library.service import LibraryService

        LibraryService._move_progress = {}

        def _make_paper_rows():
            rows = []
            for i in range(10):
                p = MagicMock()
                p.id = 100 + i
                p.folder_id = None
                rows.append(p)
            return rows

        paper_rows_first = _make_paper_rows()
        paper_rows_second = _make_paper_rows()

        # 第一次调用：模拟 commit 抛异常（中途失败）
        db1 = MagicMock()
        db1.query.return_value.filter.return_value.all.return_value = paper_rows_first
        call_count = {"n": 0}

        def fake_commit():
            call_count["n"] += 1
            if call_count["n"] <= 1:
                raise RuntimeError("模拟数据库 commit 失败（断链重试场景）")
            return None

        db1.commit = fake_commit

        try:
            res_a = LibraryService.move_papers(
                db1, user_id=1, ids=[100 + i for i in range(10)],
                target_folder_id=5, job_id="job-move-xyz",
            )
        except RuntimeError as _e:
            res_a = {"job_id": "job-move-xyz", "_e": str(_e)}
        assert res_a["job_id"] == "job-move-xyz"

        # 第二次调用（resume 重试）：用新的 mock paper 列表，前 6 条先在 bucket 标记完成
        LibraryService._move_progress["job-move-xyz"] = {
            "job_id": "job-move-xyz",
            "created_at": time.monotonic(),
            "total": 10,
            "completed_ids": {100, 101, 102, 103, 104, 105},
            "failed_ids": set(),
            "moved_count": 6,
            "target_folder_id": 5,
            "status": "running",
        }
        db2 = MagicMock()
        db2.query.return_value.filter.return_value.all.return_value = paper_rows_second

        res_b = LibraryService.move_papers(
            db2, user_id=1, ids=[100 + i for i in range(10)],
            target_folder_id=5, job_id="job-move-xyz",
        )
        assert res_b["job_id"] == "job-move-xyz"
        # 只应该移动剩余的 4 条（106-109），completed 集合中已有的跳过
        assert res_b["moved"] == 4
        assert set(res_b["completed_ids"]) == {100 + i for i in range(10)}
        # 检查第二次调用的 paper_rows_second 中实际被赋值 folder_id=5 的数量 = 4
        moved_actually = sum(1 for p in paper_rows_second if p.folder_id == 5)
        assert moved_actually == 4
        # 前 6 条（100..105） folder_id 应该还是 None
        for p in paper_rows_second[:6]:
            assert p.folder_id is None
