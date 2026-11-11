#!/usr/bin/env python3
"""
T7-2: 全项目等待场景覆盖度自动验证脚本。

按 spec.md Background 表格的完整场景清单逐一 grep 关键词匹配，输出覆盖度表。
用法：cd /home/user/medAg && python3 scripts/verify-wait-timer-coverage.py
返回 exit code 0 代表所有必覆盖项匹配成功（豁免项单独注明）。
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Tuple

ROOT = Path(__file__).resolve().parent.parent
assert (ROOT / "frontend" / "index.html").exists(), f"脚本必须放在 medAg/scripts 下运行；当前 ROOT={ROOT}"

# ----------------------------------------------------------
# 场景清单（category, 子类别, 代码位置描述, 必需匹配的关键词正则）
#   如果任一关键词匹配即视为 "✓ 已覆盖"
# ----------------------------------------------------------
SCENES_FRONTEND: List[Tuple[str, str, str, List[str]]] = [
    # 前端 11 大类（I/K 豁免）
    ("A", "createLoading 调用（31+ 处遮罩类）",
     "app.js createLoading → WaitTimer.attachToLoadingEl",
     [r"attachToLoadingEl\(el.*category:\s*['\"]ui-loading['\"]", r"loading_kind.*non-cancelable"]),

    ("B", "createCancelableLoading（10 处长任务，含取消）",
     "app.js createCancelableLoading: 降级 WaitTimer + dispose + stop reason=cancel-btn",
     [r"cancel-btn.*stop.*cancel", r"reason:\s*['\"]cancel-btn['\"]", r"cancelable.*WaitTimer"]),

    ("C-1", "侧边栏项目列表静态 loading",
     "index.html .sidebar__proj-loading 内嵌 .loading-elapsed；app.js loadProjects 启动/finally 停表",
     [r"sidebar__proj-loading.*loading-elapsed", r"loadProjects.*attachToLoadingEl", r"category.*sidebar.*load-projects"]),

    ("C-2", "侧边栏对话列表静态 loading",
     "index.html .sidebar__conv-loading；app.js loadConversations try/finally stop",
     [r"sidebar__conv-loading.*loading-elapsed", r"loadConversations.*attachToLoadingEl", r"category.*sidebar.*load-conversations"]),

    ("D", "容器内 appendChild 的非遮罩 loading（与 A/C 重叠，命中 attachToLoadingEl 即可）",
     "app.js A 类调用自动享受 attachToLoadingEl（同一入口）",
     [r"WaitTimer\.attachToLoadingEl\(el"]),

    ("E", "文献库 LibraryChat 非遮罩等待",
     "libraryChat.loading=true/false：闭包级 _libChatTimer + reuseTimer 跨 rerender 复用",
     [r"libraryChat\.loading\s*=\s*true", r"_libChatTimer\s*=\s*window\.WaitTimer\.create", r"category.*library-chat", r"reuseTimer:\s*_libChatTimer"]),

    ("F-1", "ApiClient.request 总计时（每请求）",
     "api.js request() 外层 try/finally + _netTimer.stop",
     [r"_netTimer.*network", r"category:\s*['\"]network['\"]", r"_attemptCount\s*=\s*0"]),

    ("F-2", "HTTP 429/5xx 重试退避等待（内层 sub-timer）",
     "api.js HTTP 分支 network-retry sleep timer",
     [r"network-retry-sleep", r"retry_type.*http-status", r"category:\s*['\"]network-retry['\"]"]),

    ("F-3", "NetworkError TypeError 重试退避等待（内层 sub-timer）",
     "api.js TypeError 分支 network-retry-sleep",
     [r"network-typeerror", r"category.*network-retry"]),

    ("G-1", "pendingRequests 入队起点总计时",
     "api.js _enqueueRequest：wasEmpty 时创建 pending-queue timer",
     [r"wasEmpty.*pendingDrainTimer", r"category.*pending-queue", r"pending-requests-wait"]),

    ("G-2", "_drainPendingQueue flush 总计时",
     "api.js _drainPendingQueue 创建 app-boot-pending timer",
     [r"app-boot-pending", r"pending-requests-drain", r"processed_count"]),

    ("H", "AutoComplete 进度卡跨轮询总耗时",
     "app.js renderAutoCompleteProgressCard: State._acpTimers 状态机 + reuseTimer DOM 绑定",
     [r"State\._acpTimers", r"auto-complete-progress", r"progress-running|awaiting_data", r"acp-elapsed"]),

    # 豁免项（I/K）：纯短动画 <1s 的 setTimeout，通过 ELAPSED_UI_VISIBLE_THRESHOLD_MS 自动跳过
    ("I", "（豁免）短 setTimeout 动画类",
     "阈值 2000ms 内 UI 隐藏",
     [r"ELAPSED_UI_VISIBLE_THRESHOLD_MS\s*=\s*2000"]),
    ("K", "（豁免）纯 CSS 过渡动画",
     "纯 CSS，不做 tick，天然无漂移",
     []),
]

SCENES_BACKEND: List[Tuple[str, str, str, List[str]]] = [
    ("B-1a", "httpx RetryTransport 外层总计时",
     "retry_transport.py handle_async_request → _mw_ctx('httpx-retry', subpath=...)",
     [r"_mw_ctx\(\s*['\"]httpx-retry['\"].*subpath", r"_outer\.extra\[", r"async with _mw_ctx"]),

    ("B-1b", "httpx 单跳请求计时",
     "retry_transport.py _retry_body → _mw_ctx('httpx-request')",
     [r"_mw_ctx\(\s*['\"]httpx-request['\"]"]),

    ("B-1c", "httpx 传输异常退避 sleep 内层",
     "retry_transport.py httpx-retry-sleep phase=retry_exception",
     [r"httpx-retry-sleep.*phase.*retry_exception", r"_mw_ctx\(.*httpx-retry-sleep"]),

    ("B-1d", "httpx 429/5xx 状态码退避 sleep 内层",
     "retry_transport.py httpx-retry-sleep http_status=status phase=retry_status",
     [r"httpx-retry-sleep.*http_status", r"phase.*retry_status"]),

    ("B-2a", "LLM 非流式调用退避 sleep",
     "llm_service.py _call_model → llm-retry-sleep mode=sync-call",
     [r"llm-retry-sleep.*mode.*sync-call"]),

    ("B-2b", "LLM 流式断链续跑 sleep",
     "llm_service.py llm-resume-sleep cycle/accumulated 字段",
     [r"llm-resume-sleep", r"accumulated.*len\(accumulated\)"]),

    ("B-2c", "LLM 流式 emitted==0 兜底重试 sleep",
     "llm_service.py llm-retry-sleep mode=stream-call",
     [r"llm-retry-sleep.*mode.*stream-call"]),

    ("B-3a", "PubMed MIN_INTERVAL 节流 sleep",
     "literature_search/service.py pubmed-throttle subpath=endpoint",
     [r"pubmed-throttle", r"gap_ms.*wait_s"]),

    ("B-3b", "PubMed 传输异常 retry backoff sleep",
     "literature_search/service.py pubmed-retry-sleep reason=transport-exception",
     [r"pubmed-retry-sleep.*transport-exception"]),

    ("B-3c", "PubMed 429/5xx backoff sleep",
     "literature_search/service.py pubmed-retry-sleep reason=status-*",
     [r"pubmed-retry-sleep.*reason.*status"]),

    ("B-4a", "Crossref MIN_INTERVAL 节流 sleep",
     "journal_service.py crossref-throttle",
     [r"crossref-throttle", r"wait_s"]),

    ("B-4b", "Crossref 传输异常 retry backoff",
     "journal_service.py crossref-retry-sleep reason=transport-exception",
     [r"crossref-retry-sleep.*transport-exception"]),

    ("B-4c", "Crossref 429/5xx backoff",
     "journal_service.py crossref-retry-sleep reason=status-*",
     [r"crossref-retry-sleep.*reason.*status"]),

    ("B-5", "引用图谱 Semantic Scholar backoff delay",
     "citation_graph.py ss-retry-sleep wait_s",
     [r"ss-retry-sleep", r"_cg_mw_ctx"]),

    ("B-6a", "AutoComplete 全局 run()（auto_complete）外层总计时",
     "auto_complete.py autocomplete-run + _outer.extra",
     [r"autocomplete-run", r"_outer\.extra\[", r"stop_after_module"]),

    ("B-6b", "AutoComplete 每阶段 _generate_and_check 内层",
     "auto_complete.py autocomplete-stage module + timeout_s + check_score",
     [r"autocomplete-stage", r"_s\.extra\[", r"check_timeout_s", r"check_score"]),
]


def grep(root: Path, pattern: str, scope: List[str]) -> List[str]:
    """Grep 关键词（PCRE，支持跨行 .*? 匹配多行），返回命中文件列表。"""
    # 用 Python re.search 直接扫读文件；每行一个 pattern（性能足够）
    matched: List[str] = []
    exts = (".js", ".py", ".html", ".css")
    rx = re.compile(pattern, re.S | re.I)
    target_dirs = [root / s for s in scope] if scope else [root]
    for td in target_dirs:
        if not td.exists():
            continue
        for p in td.rglob("*") if td.is_dir() else [td]:
            try:
                if not p.is_file(): continue
                if p.suffix not in exts: continue
                txt = p.read_text(encoding="utf-8", errors="ignore")
                if rx.search(txt):
                    matched.append(str(p))
            except Exception:
                continue
    # 去重
    return list(dict.fromkeys(matched))


def main() -> int:
    rows = []  # (scope, code, desc, covered_bool, matched_files)
    print("\n=== medAg 等待场景计时覆盖度报告 ===")
    print(f"Root: {ROOT}\n")

    front_root = ["frontend"]
    back_root = ["backend"]

    total_checked = 0
    total_covered = 0
    total_exempt = 0

    for scope_name, root_scope, scenes in [
        ("FRONTEND", front_root, SCENES_FRONTEND),
        ("BACKEND",  back_root,  SCENES_BACKEND),
    ]:
        print(f"--- {scope_name} ---")
        print(f"{'#':<4} {'Code':<6} {'状态':<6} {'场景/说明'}")
        for idx, (code, title, _desc, patterns) in enumerate(scenes, 1):
            is_exempt = code in ("I", "K") or code.startswith("I") or code.startswith("K")
            if is_exempt or (not patterns):
                # 豁免项：阈值或 CSS，不做匹配
                ok = True
                hits = ["（阈值/豁免）"]
                total_exempt += 1
            else:
                hits_files: List[str] = []
                for pat in patterns:
                    hits = grep(ROOT, pat, root_scope)
                    if hits:
                        hits_files = hits
                        break
                ok = bool(hits_files)
                hits = hits_files
                total_checked += 1
                if ok: total_covered += 1
            status = "✓" if ok else ("✗" if not is_exempt else "◌")
            print(f"{idx:<4} {code:<6} {status:<6} {title}")
            for f in (hits or [])[:2]:
                rel = os.path.relpath(f, str(ROOT)) if not f.startswith("（") else f
                print(f"         └ {rel}")
            if not ok and not is_exempt:
                # 提示缺少的 pattern
                print(f"         !! 未命中任一 pattern: {patterns[:3]}")
        print()

    cov_pct = (100.0 * total_covered / total_checked) if total_checked else 100.0
    print(f"非豁免必覆盖项：{total_covered}/{total_checked}，覆盖率 {cov_pct:.1f}%")
    print(f"豁免项：{total_exempt}")
    if total_checked == total_covered:
        print("🎉 所有必覆盖场景均已命中。")
        return 0
    print("❌ 存在未覆盖的必覆盖场景，请按清单逐一补齐。", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
