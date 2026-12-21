"""运行验证：在 <workdir>/repo 下执行命令（可选先执行安装命令），带超时、日志与结果记录。

写出：
  logs/setup.log       安装命令日志（如提供 setup_command）
  logs/verify.log      主命令日志
  run.json             退出码、耗时、是否超时、输出尾部、日志路径、环境提示
"""

from __future__ import annotations

import os
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from paper2code.common import Paper2CodeError, safe_int, write_json, write_text

MAX_LOG_CHARS = 300_000
TAIL_CHARS = 4000
SETUP_TAIL_CHARS = 1500

_HINTS: list[tuple[re.Pattern, str]] = [
    (
        re.compile(r"ModuleNotFoundError: No module named ['\"]([^'\"]+)['\"]"),
        "缺少 Python 依赖 `{0}`：可先执行 setup 命令安装依赖（如 `python -m pip install -r requirements.txt`），或把最小入口改为仅依赖标准库/numpy。",
    ),
    (
        re.compile(r"(?:command not found|is not recognized as an internal or external command|不是内部或外部命令)"),
        "命令不存在：请检查命令拼写与解释器名称（Windows 通常为 `python`，不是 `python3`），并确认命令在 repo/ 目录下可执行。",
    ),
    (
        re.compile(r"(CUDA[^\n]{0,40}(?:not available|not compiled|no CUDA)|Torch not compiled with CUDA|Found no NVIDIA driver)"),
        "当前环境没有可用 CUDA/GPU：请在最小入口中强制使用 CPU（device=\"cpu\"）并缩小玩具规模。",
    ),
    (
        re.compile(r"(No such file or directory|cannot find the file|FileNotFoundError)"),
        "路径错误：命令在 repo/ 下执行，请检查脚本文件名与相对路径；不要把 workdir 外的绝对路径写死在代码里。",
    ),
    (
        re.compile(r"(MemoryError|out of memory|Killed)"),
        "疑似内存不足：请缩小张量/批次等玩具规模（smoke test 不需要论文的完整规模）。",
    ),
]


def _kill_tree(proc: subprocess.Popen) -> None:
    """终止子进程及其进程树（Windows 用 taskkill，POSIX 用 killpg）。"""
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=15,
            )
        else:
            import signal

            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _truncate_log(text: str) -> str:
    if len(text) <= MAX_LOG_CHARS:
        return text
    head = 80_000
    tail = 40_000
    return text[:head] + f"\n\n... [日志过长，已截断 {len(text) - head - tail} 字符] ...\n\n" + text[-tail:]


def _run_command(cmd: str, cwd: Path, timeout: int, log_path: Path) -> dict:
    """执行一条 shell 命令，返回执行记录。"""
    started = time.time()
    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("MPLBACKEND", "Agg")

    timed_out = False
    output = ""
    exit_code = None
    spawn_error = ""

    try:
        kwargs: dict = {}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        else:
            kwargs["start_new_session"] = True
        proc = subprocess.Popen(
            cmd,
            shell=True,
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            **kwargs,
        )
        try:
            output, _ = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill_tree(proc)
            try:
                output, _ = proc.communicate(timeout=10)
            except Exception:
                output = output or ""
            output = (output or "") + f"\n[paper2code] 命令超时（>{timeout}s），已终止进程树。\n"
        exit_code = proc.returncode
    except Exception as e:  # 命令无法启动等
        spawn_error = str(e)
        output = (output or "") + f"\n[paper2code] 无法执行命令: {e}\n"

    duration = round(time.time() - started, 3)
    output = output or ""
    write_text(log_path, _truncate_log(output))

    hints: list[str] = []
    if timed_out:
        hints.append(f"命令超过 {timeout}s 未结束：请缩小玩具规模，或把长训练改为几步（smoke test 只验证可运行性与数值一致性）。")
    if exit_code not in (0, None) or spawn_error:
        for pattern, template in _HINTS:
            m = pattern.search(output)
            if m:
                try:
                    hint = template.format(m.group(1))
                except (IndexError, KeyError):
                    hint = template
                if hint not in hints:
                    hints.append(hint)
            if len(hints) >= 3:
                break

    passed = (not timed_out) and exit_code == 0
    return {
        "passed": passed,
        "exit_code": exit_code,
        "timed_out": timed_out,
        "duration_sec": duration,
        "output_tail": output[-TAIL_CHARS:],
        "hints": hints,
        "log_file": str(log_path),
        "timed_out_seconds": timeout,
        "spawn_error": spawn_error,
    }


def run_verify(
    workdir: str | Path,
    command: str,
    setup_command: str | None = None,
    timeout: int = 300,
) -> dict:
    """在 <workdir>/repo 下运行 setup（可选）与主命令，写出 run.json 并返回结果。"""
    wd = Path(workdir)
    repo = wd / "repo"
    if not repo.is_dir():
        raise Paper2CodeError(f"找不到 repo 目录：{repo}。请先在 workdir/repo/ 下生成实现代码。", "missing_repo")
    command = str(command or "").strip()
    if not command:
        raise Paper2CodeError("command 不能为空：例如 \"python smoke_test.py\"。", "missing_command")
    timeout = safe_int(timeout, 300, 1, 1800)
    logs_dir = wd / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    setup_record = None
    if setup_command and str(setup_command).strip():
        setup_record = _run_command(str(setup_command).strip(), repo, timeout, logs_dir / "setup.log")
        setup_record["command"] = str(setup_command).strip()
        setup_record["output_tail"] = setup_record["output_tail"][-SETUP_TAIL_CHARS:]

    if setup_record is not None and not setup_record["passed"]:
        main_record = {
            "passed": False,
            "exit_code": None,
            "timed_out": False,
            "duration_sec": 0.0,
            "output_tail": "",
            "hints": ["安装命令（setup）执行失败，主命令已跳过；请先根据 logs/setup.log 修复安装问题，或改用无需额外依赖的最小入口。"],
            "log_file": "",
            "timed_out_seconds": timeout,
            "spawn_error": "",
            "skipped": True,
        }
    else:
        main_record = _run_command(command, repo, timeout, logs_dir / "verify.log")
        main_record["command"] = command

    overall_passed = bool(main_record["passed"])
    run_record = {
        "ok": True,
        "passed": overall_passed,
        "command": command,
        "setup_command": (str(setup_command).strip() if setup_command else ""),
        "cwd": str(repo.resolve()),
        "exit_code": main_record["exit_code"],
        "timed_out": main_record["timed_out"],
        "skipped": main_record.get("skipped", False),
        "duration_sec": main_record["duration_sec"],
        "timeout_sec": timeout,
        "output_tail": main_record["output_tail"],
        "hints": main_record["hints"],
        "log_file": main_record["log_file"],
        "setup": setup_record,
        "executed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    write_json(wd / "run.json", run_record)

    summary = {
        "ok": True,
        "passed": overall_passed,
        "command": command,
        "setup_command": run_record["setup_command"],
        "cwd": run_record["cwd"],
        "exit_code": run_record["exit_code"],
        "timed_out": run_record["timed_out"],
        "skipped": run_record["skipped"],
        "duration_sec": run_record["duration_sec"],
        "timeout_sec": timeout,
        "output_tail": run_record["output_tail"][-TAIL_CHARS:],
        "hints": run_record["hints"],
        "log_file": run_record["log_file"],
        "setup": (
            {
                "passed": setup_record["passed"],
                "exit_code": setup_record["exit_code"],
                "duration_sec": setup_record["duration_sec"],
                "output_tail": setup_record["output_tail"],
                "log_file": setup_record["log_file"],
            }
            if setup_record
            else None
        ),
        "next_steps": (
            [
                "运行通过。把输出中可对照论文的数值写入 workdir/checks.json（可选），然后调用 paper2code_report 生成报告。"
            ]
            if overall_passed
            else [
                "运行失败：请根据 output_tail / hints / logs/verify.log 修复 repo/ 中的代码，再重新调用 paper2code_verify。"
                "若失败来自环境限制（无 GPU、无法安装大型依赖），请在最终答复与报告局限中如实说明，并尽量提供仅依赖标准库/numpy 的最小可运行入口。"
            ]
        ),
    }
    return summary
