"""DEV-26 CLI 入口：与 GUI 共用核心引擎。"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from moma_billing import __version__
from moma_billing.config import load_config, load_models
from moma_billing.core.pipeline import run
from moma_billing.models import IssueLevel


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="moma-billing", description="移动模型费用分摊工具")
    p.add_argument("--flows", nargs="+", required=False, help="流水文件或目录（可多个）")
    p.add_argument("--bills", nargs="+", required=False, help="账单文件或目录（可多个）")
    p.add_argument("--users", required=False, help="用户信息包中间表 xlsx")
    p.add_argument("--out", required=False, help="输出目录，默认当前目录 output/")
    p.add_argument("--config", required=False, help="指定 config.yaml 路径")
    p.add_argument("--overwrite", action="store_true", help="允许覆盖同名输出文件")
    p.add_argument("--version", action="store_true", help="显示版本号")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.version:
        print(__version__)
        return 0
    if not args.flows or not args.users:
        print("错误：必须提供 --flows 与 --users", file=sys.stderr)
        return 2
    cfg_path = Path(args.config) if args.config else None
    cfg = load_config(cfg_path)
    if args.overwrite:
        cfg["overwrite_existing"] = True
    registry = load_models(cfg)
    inputs = list(args.flows or []) + list(args.bills or [])
    res = run(cfg, registry, [Path(p) for p in inputs], [Path(args.users)],
              Path(args.out) if args.out else None)

    errs = [i for i in res.issues if i.level == IssueLevel.ERROR]
    warns = [i for i in res.issues if i.level == IssueLevel.WARNING]
    s = res.summary
    print(f"流水 {s.flow_rows} 行 / 模型 {len(s.models)} 个 / 账期 {','.join(s.periods)}")
    print(f"用户表 {s.user_keys} 个账户（在职 {s.active_users} / 离职 {s.resigned_users} / 公摊 {s.public_keys}）")
    print(f"已分配 {s.allocated_fee:.2f} 元（含公摊 {s.public_fee:.2f} 元），"
          f"未分配 {s.unallocated_keys} 个 api_key / {s.unallocated_fee:.2f} 元")
    print(f"阻断错误 {len(errs)} 项，警告 {len(warns)} 项")
    for i in errs[:20]:
        print(f"  [ERROR] {i.code} {i.message} {i.source_file} {i.sheet} {i.row}")
    if errs:
        print("存在阻断错误，未生成输出文件", file=sys.stderr)
        return 1
    for k, path in res.output_paths.items():
        print(f"  {k}: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
