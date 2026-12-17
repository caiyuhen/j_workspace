#!/usr/bin/env python3
"""离线算法评估 CLI：baseline / claims / retrieval / metrics。

只读取本地 JSON/JSONL，不访问网络、数据库、模型、RAG 或 OOH，也不触发重新
生成。评估完成不代表临床可用或已完成临床盲评；检索命中也不等于临床支持。

示例：
  python scripts/algorithm_evaluation.py baseline --input cases.json --output baseline.json
  python scripts/algorithm_evaluation.py claims -i claims.jsonl
  python scripts/algorithm_evaluation.py retrieval -i retrieval-cases.json -o retrieval.json
  python scripts/algorithm_evaluation.py metrics -i events.jsonl -o metrics.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Sequence


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evaluation.algorithm_evaluation import (  # noqa: E402
    evaluate_baseline,
    evaluate_claims,
    evaluate_metrics,
    evaluate_retrieval,
    load_cases,
    load_jsonl,
)


def _add_input_output_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("input_path", nargs="?", help="输入 JSON/JSONL 路径")
    parser.add_argument("output_path", nargs="?", help="可选输出 JSON 路径")
    parser.add_argument("-i", "--input", dest="input_option", help="输入路径（同位置参数）")
    parser.add_argument("-o", "--output", dest="output_option", help="输出 JSON 路径")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="WCDM P2 纯本地算法评估；不执行真实生成，不声明临床有效性。"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    baseline = subparsers.add_parser("baseline", help="核对冻结计划基线值与原始测量事实")
    _add_input_output_arguments(baseline)

    claims = subparsers.add_parser("claims", help="汇总人工 RAG 主张支持标注与 Wilson 区间")
    _add_input_output_arguments(claims)

    retrieval = subparsers.add_parser(
        "retrieval", help="评估离线检索 hit@k、recall@k、MRR 与引用精确率"
    )
    _add_input_output_arguments(retrieval)

    metrics = subparsers.add_parser("metrics", help="汇总 JSONL 运行事件与 stage 分位数")
    _add_input_output_arguments(metrics)
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    input_path = args.input_option or args.input_path
    output_path = args.output_option or args.output_path
    if not input_path:
        parser.error("必须通过 --input 或位置参数提供输入路径")

    try:
        if args.command == "baseline":
            result: Dict[str, Any] = evaluate_baseline(load_cases(input_path))
        elif args.command == "claims":
            result = evaluate_claims(load_jsonl(input_path))
        elif args.command == "retrieval":
            result = evaluate_retrieval(
                load_cases(input_path, input_name="retrieval")
            )
        else:
            result = evaluate_metrics(load_jsonl(input_path))

        rendered = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
        if output_path:
            output = Path(output_path)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered + "\n", encoding="utf-8")
        print(rendered)
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"评估输入错误：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
