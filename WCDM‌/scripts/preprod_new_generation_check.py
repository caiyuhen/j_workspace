#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""status=new 生成链路 · 预发布环境补测脚本（仅依赖 Python 标准库）。

覆盖文档中此前未做真机验证的三个错误码及 new 正常链路：
  - happy             ：new 同步生成成功，校验 plan/roadMap 契约（200/0）
  - concurrency       ：同患者并发，第二个请求立即 409/40901；首个请求最终成功
  - ooh-unconfigured  ：OOH 凭证缺失短路，预期 503/50301（需先按 RUNBOOK 改配置并重启）
  - ooh-unreachable   ：OOH 服务不可达，文档预期 503/50301；若实测 500/50001 则记为文档偏差
  - generate-failed   ：流水线内部异常，预期 500/50001（必须先完成故障注入）

安全约束：
  1. 必须显式 --env preprod/staging/test，脚本不提供 production 选项；
  2. 所有 new 调用必须显式 --allow-generation（可能新建计划/任务并回推 OOH）；
  3. generate-failed 还必须显式 --fault-injected；
  4. 默认先做一次 ACTIVE 只读预检，患者不存在则中止；
  5. 客户端超时不会中断服务端已开始的生成，超时后请用 status=ACTIVE 核查最终结果。

用法示例：
  # 只看将要执行的请求，不发任何网络调用
  python scripts/preprod_new_generation_check.py \
    --env preprod --base-url http://preprod:8020 --patient-id 80005483 \
    --mode concurrency --allow-generation --dry-run

  # 并发互斥 + 首个生成全链路（可能耗时约 10 分钟）
  python scripts/preprod_new_generation_check.py \
    --env preprod --base-url http://preprod:8020 --patient-id <预发布测试患者> \
    --mode concurrency --allow-generation --generation-timeout 1800

  # OOH 凭证缺失（先清空 ooh.private_key_base64 并重启预发布服务）
  python scripts/preprod_new_generation_check.py \
    --env preprod --base-url http://preprod:8020 --patient-id <测试患者> \
    --mode ooh-unconfigured --allow-generation

退出码：0=全部通过；1=存在 FAIL；2=BLOCKED（环境/时序导致无法判定）。
结果证据：默认写入 ./preprod_new_generation_result_<时间戳>.json，可用 --out 指定。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

MAIN_PATH = "/api/openapi/v1/management"
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d:[0-5]\d$")
PLAN_STATUSES = {"DRAFT", "CONFIRMED", "ACTIVE", "ARCHIVED"}

RUNBOOK = """
故障模式准备步骤（预发布环境，操作后记得还原配置并重启）：
1) ooh-unconfigured
   - 停止服务；将 config.yaml 中 ooh.private_key_base64 置空（或移除 app_id/base_url）；
   - 启动服务，确认日志出现“OOH 凭证未配置”；再执行本模式。
   - 原理：auto_refresh_service.ooh_configured() 三者任一为空即短路返回 ooh_not_configured。
2) ooh-unreachable
   - 保持 app_id/private_key 非空，将 ooh.base_url 改为不可达地址（如 http://10.255.255.1:9）；
   - 重启服务后执行本模式。
   - 注意：代码仅在“凭证缺失”时显式映射 50301；OOH 调用抛异常可能被归一化为 50001，
     若出现该结果，脚本会按“文档与实现不一致”记 FAIL 并保留证据。
3) generate-failed（任选其一，注入后必须确认故障已生效）
   - 将 LLM base_url 指向不可用地址（OOH 仍可正常取数），使流水线在画像/方案阶段失败；或
   - 在预发布测试分支对 app.services.agent_service.run_full_pipeline 注入 RuntimeError。
   - 执行时必须加 --fault-injected，防止未注入时误触发一次真实生成。
""".strip()


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def http_json(base_url: str, body: Dict[str, Any], timeout: float) -> Dict[str, Any]:
    """发送 POST JSON，统一返回 status/content_type/body/durationMs/error。"""
    url = base_url.rstrip("/") + MAIN_PATH
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Accept": "application/json",
        },
    )
    started = time.monotonic()
    result: Dict[str, Any] = {
        "url": url,
        "requestBody": body,
        "httpStatus": None,
        "contentType": None,
        "response": None,
        "rawResponse": None,
        "durationMs": None,
        "clientError": None,
    }
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status, ctype, text = resp.status, resp.headers.get("Content-Type", ""), resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        status, ctype, text = exc.code, exc.headers.get("Content-Type", ""), exc.read().decode("utf-8")
    except Exception as exc:  # 超时、连接拒绝等
        result["durationMs"] = round((time.monotonic() - started) * 1000, 2)
        result["clientError"] = f"{type(exc).__name__}: {exc}"
        return result

    result["durationMs"] = round((time.monotonic() - started) * 1000, 2)
    result["httpStatus"] = status
    result["contentType"] = ctype
    result["rawResponse"] = text
    try:
        result["response"] = json.loads(text)
    except Exception:
        pass
    return result


class Run:
    def __init__(self, args: argparse.Namespace, usr: str):
        self.args = args
        self.usr = usr
        self.started_at = now_iso()
        self.checks: List[Dict[str, Any]] = []

    def body(self, status: str) -> Dict[str, Any]:
        return {
            "patient_id": self.args.patient_id,
            "logusr": self.usr,
            "manage_plan": "Y",
            "manage_task": "Y",
            "status": status,
        }

    def add(
        self,
        cid: str,
        title: str,
        expected: str,
        actual_result: Dict[str, Any],
        passed: bool,
        *,
        blocked: bool = False,
        issue: Optional[Dict[str, Any]] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> None:
        response = actual_result.get("response")
        actual = {
            "httpStatus": actual_result.get("httpStatus"),
            "code": response.get("code") if isinstance(response, dict) else None,
            "message": response.get("message") if isinstance(response, dict) else None,
            "durationMs": actual_result.get("durationMs"),
            "clientError": actual_result.get("clientError"),
        }
        if extra:
            actual.update(extra)
        status = "BLOCKED" if blocked else ("PASS" if passed else "FAIL")
        self.checks.append({
            "id": cid,
            "title": title,
            "status": status,
            "expected": expected,
            "actual": actual,
            "issue": issue,
            "evidence": actual_result,
        })
        print(f"[{status}] {cid} {title} | 期望 {expected} | 实际 {json.dumps(actual, ensure_ascii=False)}")

    def expect_error(
        self,
        cid: str,
        title: str,
        result: Dict[str, Any],
        exp_http: int,
        exp_code: int,
        *,
        mismatch_issue: Optional[Dict[str, Any]] = None,
    ) -> bool:
        resp = result.get("response")
        actual_code = resp.get("code") if isinstance(resp, dict) else None
        ok = (
            result.get("httpStatus") == exp_http
            and actual_code == exp_code
            and isinstance(resp, dict)
            and resp.get("data") is None
        )
        issue = None
        if not ok:
            issue = mismatch_issue or {
                "severity": "高",
                "expected": f"HTTP {exp_http} / code={exp_code} / data=null",
                "actual": f"HTTP {result.get('httpStatus')} / code={actual_code}",
                "suggestion": "核对错误码映射、服务端日志与故障注入是否生效",
            }
        self.add(cid, title, f"HTTP {exp_http} / code={exp_code} / data=null", result, ok, issue=issue)
        return ok

    def summary(self) -> Dict[str, int]:
        out = {"total": len(self.checks), "passed": 0, "failed": 0, "blocked": 0}
        for c in self.checks:
            if c["status"] == "PASS":
                out["passed"] += 1
            elif c["status"] == "BLOCKED":
                out["blocked"] += 1
            else:
                out["failed"] += 1
        return out

    def write_report(self) -> Path:
        finished_at = now_iso()
        report = {
            "report": "status=new 生成链路预发布补测",
            "runId": self.usr,
            "environment": self.args.env,
            "baseUrl": self.args.base_url,
            "patientId": self.args.patient_id,
            "mode": self.args.mode,
            "startedAt": self.started_at,
            "finishedAt": finished_at,
            "summary": self.summary(),
            "checks": self.checks,
        }
        out = Path(self.args.out) if self.args.out else Path(
            f"preprod_new_generation_result_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        )
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n证据文件：{out.resolve()}")
        print(f"统计：{report['summary']}")
        return out


def validate_success_payload(result: Dict[str, Any], patient_id: int) -> List[str]:
    """返回契约问题列表；空列表表示通过。"""
    problems: List[str] = []
    resp = result.get("response")
    if not isinstance(resp, dict):
        return ["响应不是合法 JSON 对象"]
    if set(resp) != {"code", "message", "data"}:
        problems.append("外层信封字段不是 code/message/data")
    if resp.get("code") != 0:
        return problems + [f"业务码非 0：{resp.get('code')}"]
    data = resp.get("data")
    if not isinstance(data, dict):
        return problems + ["data 不是对象"]
    if data.get("patientId") != patient_id:
        problems.append(f"data.patientId={data.get('patientId')}，期望 {patient_id}")

    plan = data.get("plan")
    if not isinstance(plan, dict):
        problems.append("缺少 plan 对象")
    else:
        for field in ("planId", "title", "status", "confirmation", "planContent"):
            if field not in plan:
                problems.append(f"plan 缺少字段 {field}")
        if plan.get("status") not in PLAN_STATUSES:
            problems.append(f"plan.status 非法：{plan.get('status')}")
        content = plan.get("planContent")
        if not isinstance(content, dict) or not content:
            problems.append("plan.planContent 不是非空对象")
        else:
            meta = content.get("planMeta")
            if not isinstance(meta, dict):
                problems.append("planContent.planMeta 不是对象")
            elif meta.get("status") != plan.get("status"):
                problems.append(
                    f"planMeta.status={meta.get('status')} 与 plan.status={plan.get('status')} 不一致"
                )

    road_map = data.get("roadMap")
    if not isinstance(road_map, list) or not road_map:
        problems.append("roadMap 为空或非数组")
        return problems
    for index, stage in enumerate(road_map, 1):
        if not isinstance(stage, dict):
            problems.append(f"阶段 {index} 不是对象")
            continue
        if stage.get("schemeStageNo") != index:
            problems.append(f"阶段 {index} schemeStageNo 不连续：{stage.get('schemeStageNo')}")
        if set(stage) != {"schemeStageNo", "stageSendTime", "stageSendTimeUnit", "list"}:
            problems.append(f"阶段 {index} 字段集不符合 roadMap 契约")
        items = stage.get("list")
        if not isinstance(items, list) or not items:
            problems.append(f"阶段 {index} list 为空或非数组")
            continue
        for item in items:
            if not isinstance(item, dict):
                problems.append(f"阶段 {index} 存在非对象任务")
                continue
            if not TIME_RE.match(str(item.get("itemSendTime", ""))):
                problems.append(f"阶段 {index} itemSendTime 非 HH:MM:SS：{item.get('itemSendTime')}")
            if item.get("itemType") not in (0, 2, 7):
                problems.append(f"阶段 {index} itemType 越界：{item.get('itemType')}")
    return problems


def run_precheck(run: Run) -> bool:
    body = run.body("ACTIVE")
    body["manage_task"] = "N"
    result = http_json(run.args.base_url, body, run.args.read_timeout)
    resp = result.get("response")
    code = resp.get("code") if isinstance(resp, dict) else None
    ok = result.get("httpStatus") == 200 and code == 0
    run.add(
        "PRE-01", "执行前 ACTIVE 只读预检（确认服务与测试患者）",
        "HTTP 200 / code=0", result, ok,
        issue=None if ok else {
            "severity": "高",
            "expected": "患者已有可读计划，服务正常",
            "actual": f"HTTP {result.get('httpStatus')} / code={code} / {result.get('clientError')}",
            "suggestion": "更换为预发布库中存在计划的测试患者，或先手工完成一次生成",
        },
    )
    return ok


def run_happy(run: Run) -> None:
    result = http_json(run.args.base_url, run.body("new"), run.args.generation_timeout)
    resp = result.get("response")
    code = resp.get("code") if isinstance(resp, dict) else None
    ok = result.get("httpStatus") == 200 and code == 0
    run.add("NEW-01", "status=new 同步生成并返回成功", "HTTP 200 / code=0", result, ok)
    if ok:
        problems = validate_success_payload(result, run.args.patient_id)
        run.add(
            "NEW-02", "plan/roadMap 响应契约校验",
            "plan 完整且双层 status 一致；roadMap 阶段连续、任务字段合法",
            result, not problems,
            extra={"contractProblems": problems},
            issue=None if not problems else {
                "severity": "中", "expected": "符合文档第 4 章与 roadMap 契约",
                "actual": "；".join(problems), "suggestion": "核对生成结果归一化与任务转换逻辑",
            },
        )


def run_concurrency(run: Run) -> None:
    first_result: Dict[str, Any] = {}

    def first_call() -> None:
        first_result.update(http_json(
            run.args.base_url, run.body("new"), run.args.generation_timeout
        ))

    thread = threading.Thread(target=first_call, name="new-generation-first", daemon=True)
    thread.start()
    print(f"等待 {run.args.ready_delay}s，让首个请求取得患者级生成锁……")
    time.sleep(run.args.ready_delay)

    if not thread.is_alive():
        run.add(
            "CON-01", "并发前置：首个请求在 ready-delay 内仍在运行",
            "首个请求保持运行且已持有生成锁", first_result or {"note": "首个请求仍在启动"},
            False, blocked=True,
            issue={
                "severity": "信息",
                "expected": f"ready-delay={run.args.ready_delay}s 时首个请求仍在生成",
                "actual": "首个请求已结束或尚未产生结果",
                "suggestion": "若首个请求已快速失败，先排查其响应；若只是启动较慢，增大 --ready-delay",
            },
        )
        return

    second = http_json(run.args.base_url, run.body("new"), run.args.second_timeout)
    resp = second.get("response")
    code = resp.get("code") if isinstance(resp, dict) else None
    elapsed = second.get("durationMs") or 0
    immediate = elapsed <= run.args.lock_sla_ms
    ok = (
        second.get("httpStatus") == 409
        and code == 40901
        and immediate
        and isinstance(resp, dict)
        and resp.get("data") is None
    )
    run.add(
        "CON-01", "同患者第二个 new 请求立即被幂等锁拒绝",
        f"HTTP 409 / code=40901 / 耗时≤{run.args.lock_sla_ms}ms",
        second, ok,
        issue=None if ok else {
            "severity": "高",
            "expected": "409/40901，且不排队等待",
            "actual": f"HTTP {second.get('httpStatus')} / code={code} / {elapsed}ms / "
                      f"clientError={second.get('clientError')}",
            "suggestion": "检查 auto_refresh_service 进程内锁；若第二个请求开始生成，可能造成重复计划",
        },
    )

    thread.join(run.args.generation_timeout)
    if thread.is_alive():
        run.add(
            "CON-02", "首个生成请求在超时前完成",
            f"≤{run.args.generation_timeout}s 返回", first_result, False, blocked=True,
            extra={"note": "客户端等待超时；服务端生成通常仍会继续，请稍后用 ACTIVE 核查"},
        )
        return

    first_resp = first_result.get("response")
    first_code = first_resp.get("code") if isinstance(first_resp, dict) else None
    first_ok = first_result.get("httpStatus") == 200 and first_code == 0
    run.add("CON-02", "首个生成请求最终成功", "HTTP 200 / code=0", first_result, first_ok)
    if first_ok:
        problems = validate_success_payload(first_result, run.args.patient_id)
        run.add(
            "CON-03", "首个请求的 plan/roadMap 契约校验",
            "plan 完整且双层 status 一致；roadMap 阶段连续、任务字段合法",
            first_result, not problems,
            extra={"contractProblems": problems},
        )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="status=new 生成链路预发布补测（仅标准库）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=RUNBOOK,
    )
    parser.add_argument("--env", required=True, choices=["preprod", "staging", "test"],
                        help="环境标识；禁止用于 production")
    parser.add_argument("--base-url", default="http://127.0.0.1:8020",
                        help="服务根地址，默认 http://127.0.0.1:8020")
    parser.add_argument("--patient-id", type=int, required=True, help="预发布测试患者 OOH ID（正整数）")
    parser.add_argument("--mode", required=True,
                        choices=["happy", "concurrency", "ooh-unconfigured",
                                 "ooh-unreachable", "generate-failed"])
    parser.add_argument("--allow-generation", action="store_true",
                        help="显式确认：new 请求可能真实生成计划/任务并回推 OOH")
    parser.add_argument("--fault-injected", action="store_true",
                        help="generate-failed 模式必填：确认故障注入已生效")
    parser.add_argument("--generation-timeout", type=float, default=1800,
                        help="首个/new 生成请求读超时秒数，默认 1800")
    parser.add_argument("--read-timeout", type=float, default=60,
                        help="ACTIVE 预检读超时秒数，默认 60")
    parser.add_argument("--second-timeout", type=float, default=30,
                        help="并发第二个请求超时秒数，默认 30；正常应在毫秒级返回 409")
    parser.add_argument("--ready-delay", type=float, default=8,
                        help="首个请求发出后等待其取得锁的秒数，默认 8")
    parser.add_argument("--lock-sla-ms", type=float, default=10000,
                        help="40901 响应耗时上限毫秒，默认 10000")
    parser.add_argument("--skip-precheck", action="store_true", help="跳过 ACTIVE 只读预检")
    parser.add_argument("--dry-run", action="store_true", help="只打印计划请求，不发送网络调用")
    parser.add_argument("--out", default="", help="JSON 证据文件路径")
    args = parser.parse_args()

    if args.patient_id <= 0:
        parser.error("--patient-id 必须为正整数")
    if not args.allow_generation:
        parser.error("new 调用可能产生真实业务数据，必须显式加 --allow-generation")
    if args.mode == "generate-failed" and not args.fault_injected:
        parser.error("generate-failed 模式必须先完成故障注入并加 --fault-injected")

    usr = f"preprod-new-{datetime.now().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6]}"
    run = Run(args, usr)
    print(f"目标环境：{args.env} | {args.base_url} | 患者 {args.patient_id} | 模式 {args.mode}")
    print(f"本次 logusr：{usr}")

    if args.dry_run:
        precheck_body = run.body("ACTIVE")
        precheck_body["manage_task"] = "N"
        plans = [("PRE-01", "ACTIVE 只读预检", precheck_body)] if not args.skip_precheck else []
        plans.append(("NEW", "new 生成请求", run.body("new")))
        if args.mode == "concurrency":
            plans.append(("CON-01", "并发第二个 new 请求（延迟发送）", run.body("new")))
        for cid, title, body in plans:
            print(f"[DRY-RUN] {cid} {title}: POST {args.base_url.rstrip('/')}{MAIN_PATH}")
            print(json.dumps(body, ensure_ascii=False))
        print("未发送任何网络请求。")
        return 0

    if not args.skip_precheck and not run_precheck(run):
        run.write_report()
        return 1

    if args.mode == "happy":
        run_happy(run)
    elif args.mode == "concurrency":
        run_concurrency(run)
    elif args.mode == "ooh-unconfigured":
        result = http_json(run.args.base_url, run.body("new"), args.generation_timeout)
        run.expect_error("OOH-01", "OOH 凭证缺失返回 50301", result, 503, 50301)
    elif args.mode == "ooh-unreachable":
        result = http_json(run.args.base_url, run.body("new"), args.generation_timeout)
        resp = result.get("response")
        actual_code = resp.get("code") if isinstance(resp, dict) else None
        mismatch = None
        if result.get("httpStatus") == 500 and actual_code == 50001:
            mismatch = {
                "severity": "中",
                "title": "文档称 OOH 不可达返回 50301，实测被归一化为 50001",
                "expected": "HTTP 503 / code=50301（文档第 7 章：OOH 凭证未配置或服务不可用）",
                "actual": "HTTP 500 / code=50001",
                "codeReference": "app/services/roadmap_service.py trigger_generation："
                                 "仅 reason=ooh_not_configured 映射 50301，其余流水线异常统一映射 50001",
                "suggestion": "区分 OOH 网络/鉴权异常并映射 50301，或收窄文档 50301 的触发描述",
            }
        run.expect_error("OOH-02", "OOH 服务不可达的错误码与文档一致", result, 503, 50301,
                         mismatch_issue=mismatch)
    elif args.mode == "generate-failed":
        result = http_json(run.args.base_url, run.body("new"), args.generation_timeout)
        run.expect_error("GEN-01", "流水线内部异常返回 50001", result, 500, 50001)

    report_path = run.write_report()
    summary = run.summary()
    if summary["failed"]:
        return 1
    if summary["blocked"]:
        print(f"存在 BLOCKED 项，无法判定；证据：{report_path}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
