#!/usr/bin/env python3
"""paper2code 命令行入口。

用法（每个子命令都向 stdout 输出单个 JSON 对象）：
  python cli.py doctor
  python cli.py fetch <arxiv-id|url|本地文件> [--workdir DIR] [--slug SLUG] [--timeout 45] [--offline]
  python cli.py audit-check <workdir>
  python cli.py anchor-check <workdir> [--min-coverage 0.8] [--repo DIR]
  python cli.py verify <workdir> --command "python smoke_test.py" [--setup "pip install -r requirements.txt"] [--timeout 300]
  python cli.py report <workdir>
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
import traceback
from pathlib import Path

# 以脚本方式运行时，确保可以 import paper2code 包
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from paper2code import __version__  # noqa: E402
from paper2code.common import Paper2CodeError  # noqa: E402


def _force_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass


def _print(obj: dict, code: int = 0) -> int:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")
    sys.stdout.flush()
    return code


def cmd_doctor(_args: argparse.Namespace) -> int:
    import importlib.util
    import shutil
    import urllib.request

    pypdf_ok = importlib.util.find_spec("pypdf") is not None or importlib.util.find_spec("PyPDF2") is not None
    workdir = Path.cwd()
    writable = True
    try:
        probe = workdir / ".paper2code_write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except Exception:
        writable = False

    network = {"reachable": False, "detail": ""}
    try:
        req = urllib.request.Request(
            "https://export.arxiv.org/api/query?id_list=1706.03762&max_results=1",
            headers={"User-Agent": "dsh-paper2code-doctor/0.1"},
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            network = {"reachable": resp.status == 200, "detail": f"HTTP {resp.status}"}
    except Exception as e:
        network = {"reachable": False, "detail": str(e)[:160]}

    return _print({
        "ok": True,
        "paper2code_version": __version__,
        "python": {
            "version": platform.python_version(),
            "executable": sys.executable,
            "ok": sys.version_info >= (3, 9),
        },
        "pypdf_available": pypdf_ok,
        "pypdf_hint": "" if pypdf_ok else "未安装 pypdf：arXiv HTML / LaTeX 源码路径不受影响；仅当论文只能走 PDF 兜底时需要 `pip install pypdf`。",
        "network": network,
        "cwd": str(workdir),
        "cwd_writable": writable,
        "git_available": shutil.which("git") is not None,
        "notes": [
            "核心流水线仅依赖 Python 标准库；pypdf 为可选依赖。",
            "若网络不可达，fetch 无法抓取 arXiv 论文，但可以使用本地 PDF/TeX/Markdown 文件。",
        ],
    })


def cmd_fetch(args: argparse.Namespace) -> int:
    from paper2code.fetch import fetch_paper

    result = fetch_paper(
        source=args.source,
        workdir=args.workdir,
        slug=args.slug,
        timeout=args.timeout,
        offline=args.offline,
    )
    return _print(result)


def cmd_audit_check(args: argparse.Namespace) -> int:
    from paper2code.audit import run_audit_check

    return _print(run_audit_check(args.workdir))


def cmd_anchor_check(args: argparse.Namespace) -> int:
    from paper2code.anchors import run_anchor_check

    return _print(run_anchor_check(args.workdir, min_coverage=args.min_coverage, repo_dir=args.repo))


def cmd_verify(args: argparse.Namespace) -> int:
    from paper2code.verify import run_verify

    return _print(run_verify(args.workdir, command=args.command, setup_command=args.setup, timeout=args.timeout))


def cmd_report(args: argparse.Namespace) -> int:
    from paper2code.report import generate_report

    return _print(generate_report(args.workdir))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="paper2code", description="论文 → 带引用锚定的可运行实现与复现报告")
    parser.add_argument("--version", action="version", version=f"paper2code {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("doctor", help="检查 Python/pypdf/网络/工作目录")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("fetch", help="抓取并解析论文，生成工作目录")
    p.add_argument("source", help="arXiv 编号/URL，或本地 .pdf/.tex/.md/.txt/.html 路径")
    p.add_argument("--workdir", default=None, help="工作目录（默认 ./paper2code_out/<slug>）")
    p.add_argument("--slug", default=None, help="覆盖默认 slug")
    p.add_argument("--timeout", type=int, default=45, help="单次网络请求超时秒数（默认 45）")
    p.add_argument("--offline", action="store_true", help="离线模式：只允许本地文件")
    p.set_defaults(func=cmd_fetch)

    p = sub.add_parser("audit-check", help="校验 audit.json 并核验引文")
    p.add_argument("workdir")
    p.set_defaults(func=cmd_audit_check)

    p = sub.add_parser("anchor-check", help="扫描 repo/ 代码中的引用锚点")
    p.add_argument("workdir")
    p.add_argument("--min-coverage", type=float, default=0.8, help="含锚点文件占比阈值（默认 0.8）")
    p.add_argument("--repo", default=None, help="repo 目录（默认 <workdir>/repo）")
    p.set_defaults(func=cmd_anchor_check)

    p = sub.add_parser("verify", help="在 repo/ 下运行命令并记录结果")
    p.add_argument("workdir")
    p.add_argument("--command", required=True, help="要运行的主命令（在 <workdir>/repo 下执行）")
    p.add_argument("--setup", default=None, help="可选的前置安装命令")
    p.add_argument("--timeout", type=int, default=300, help="命令超时秒数（默认 300，范围 1-1800）")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("report", help="生成中文复现报告 REPORT.md")
    p.add_argument("workdir")
    p.set_defaults(func=cmd_report)

    return parser


def main(argv: list[str] | None = None) -> int:
    _force_utf8_stdio()
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:
        return int(e.code or 0)

    try:
        return int(args.func(args) or 0)
    except Paper2CodeError as e:
        return _print({"ok": False, "code": e.code, "error": e.message, "details": e.details}, code=1)
    except KeyboardInterrupt:
        return _print({"ok": False, "code": "interrupted", "error": "已取消"}, code=130)
    except Exception as e:  # 未预期异常：仍然输出 JSON，便于插件端解析
        tb = traceback.format_exc(limit=4)
        return _print({"ok": False, "code": "internal_error", "error": f"{type(e).__name__}: {e}", "traceback": tb}, code=1)


if __name__ == "__main__":
    sys.exit(main())
