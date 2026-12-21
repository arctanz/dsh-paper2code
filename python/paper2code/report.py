"""确定性中文复现报告生成：读取工作目录产物，写出 REPORT.md 与 report.json。

输入（按需存在）：
  paper.json        fetch 生成（必需）
  paper.md          fetch 生成
  contribution.md   智能体撰写（可选）
  audit.json        智能体撰写
  audit_check.json  audit-check 生成
  anchors.json      anchor-check 生成
  run.json          verify 生成
  checks.json       智能体撰写（可选）
  repo/             生成的实现仓库

报告内容不含生成时间，保证相同输入得到相同 REPORT.md。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from paper2code.common import (
    Paper2CodeError,
    clean_inline,
    read_json,
    read_text,
    write_json,
    write_text,
)

STATUS_CN = {
    "SPECIFIED": "SPECIFIED（论文已明确）",
    "PARTIALLY_SPECIFIED": "PARTIALLY_SPECIFIED（部分明确）",
    "UNSPECIFIED": "UNSPECIFIED（论文未指定）",
}
CATEGORY_CN = {
    "architecture": "architecture",
    "training": "training",
    "data": "data",
    "evaluation": "evaluation",
    "other": "other",
}


def _cell(value: Any, limit: int = 0) -> str:
    """转义为可放入 Markdown 表格单元格的单行文本。"""
    s = clean_inline(str(value if value is not None else ""))
    if limit and len(s) > limit:
        s = s[: limit - 1].rstrip() + "…"
    s = s.replace("|", "\\|")
    return s or "—"


def _fmt_author(authors: list[str], limit: int = 8) -> str:
    if not authors:
        return "—"
    shown = ", ".join(authors[:limit])
    return shown + (f" 等（共 {len(authors)} 位）" if len(authors) > limit else "")


def _load_audit(wd: Path) -> tuple[list[dict], dict | None, bool]:
    """返回 (审计项列表, audit_check 结果或 None, 核验结果是否过期)。"""
    audit_path = wd / "audit.json"
    check_path = wd / "audit_check.json"
    raw = read_json(audit_path)
    check = read_json(check_path)

    stale = False
    if raw is not None and check is not None and audit_path.is_file() and check_path.is_file():
        stale = audit_path.stat().st_mtime > check_path.stat().st_mtime + 1.0

    if check and isinstance(check.get("items"), list) and check.get("items"):
        items = []
        for it in check["items"]:
            it = dict(it)
            if stale:
                it["quote_verified"] = None
                it["quote_method"] = None
                it["section_match"] = None
            items.append(it)
        return items, check, stale

    # 只有 audit.json：做轻量归一化（不含引文核验结果）
    raw_items = None
    if isinstance(raw, dict):
        raw_items = raw.get("items")
    elif isinstance(raw, list):
        raw_items = raw
    items = []
    if isinstance(raw_items, list):
        for idx, it in enumerate(raw_items, start=1):
            if not isinstance(it, dict):
                continue
            ev = it.get("evidence") if isinstance(it.get("evidence"), dict) else {}
            alts = it.get("alternatives") or it.get("alternative") or []
            if isinstance(alts, str):
                alts = [alts] if alts.strip() else []
            items.append({
                "id": clean_inline(str(it.get("id") or f"A{idx:02d}")),
                "item": clean_inline(str(it.get("item") or it.get("detail") or it.get("name") or "")),
                "category": clean_inline(str(it.get("category", ""))).lower(),
                "status": clean_inline(str(it.get("status", ""))).upper().replace("-", "_").replace(" ", "_"),
                "decision": clean_inline(str(it.get("decision", ""))),
                "assumption": clean_inline(str(it.get("assumption") or it.get("reason") or "")),
                "alternatives": [clean_inline(str(a)) for a in alts if str(a).strip()],
                "evidence_source": clean_inline(str(ev.get("source") or "paper")),
                "evidence_section": clean_inline(str(ev.get("section") or "")),
                "evidence_url": clean_inline(str(ev.get("url") or "")),
                "quote": clean_inline(str(ev.get("quote") or "")),
                "quote_verified": None,
                "quote_method": None,
                "section_match": None,
                "found_in_sections": [],
            })
    return items, check, stale


def _evidence_cell(it: dict) -> str:
    if it.get("evidence_source") == "official_code":
        return "官方代码：" + _cell(it.get("evidence_url") or "—", 120)
    section = it.get("evidence_section") or ""
    quote = it.get("quote") or ""
    status = it.get("status") or ""
    if quote:
        prefix = f"§{section} — " if section else ""
        return prefix + "“" + _cell(quote, 180) + "”"
    if status == "UNSPECIFIED":
        return "—（论文未指定）"
    if section:
        return f"§{section}（未提供引文）"
    return "—"


def _verify_cell(it: dict) -> str:
    if it.get("evidence_source") == "official_code" and it.get("status") != "UNSPECIFIED":
        return "官方代码（未做原文比对）"
    verified = it.get("quote_verified")
    if verified is True:
        method = it.get("quote_method") or ""
        mark = "✓ 已检出"
        if method == "loose":
            mark += "（排版归一化后匹配）"
        if it.get("section_match") is False:
            found = "、".join(f"§{s}" for s in (it.get("found_in_sections") or [])[:4])
            mark += f"；⚠ 章节标注不一致（实际 {found or '未知'}）"
        return mark
    if verified is False:
        return "✗ 未检出"
    if it.get("quote"):
        return "未检查"
    return "—（无需引文）"


def _alt_assumption_cell(it: dict) -> str:
    parts: list[str] = []
    if it.get("assumption"):
        parts.append("假设：" + _cell(it["assumption"], 160))
    alts = it.get("alternatives") or []
    if alts:
        parts.append("备选：" + _cell("；".join(str(a) for a in alts[:5]), 160))
    return "；".join(parts) if parts else "—"


def _normalize_checks(wd: Path) -> list[dict] | None:
    raw = read_json(wd / "checks.json")
    if raw is None:
        return None
    items = raw.get("items") if isinstance(raw, dict) else raw if isinstance(raw, list) else None
    if not isinstance(items, list):
        return None
    out = []
    for idx, it in enumerate(items, start=1):
        if not isinstance(it, dict):
            continue
        status = clean_inline(str(it.get("status", ""))).lower()
        if status not in ("match", "mismatch", "not_run"):
            status = "not_run"
        out.append({
            "name": clean_inline(str(it.get("name") or f"检查项 {idx}")),
            "paper_value": clean_inline(str(it.get("paper_value", ""))),
            "paper_source": clean_inline(str(it.get("paper_source", ""))),
            "observed_value": clean_inline(str(it.get("observed_value", ""))),
            "status": status,
            "note": clean_inline(str(it.get("note", ""))),
        })
    return out


def _file_table(anchors: dict | None) -> list[str]:
    if not anchors:
        return ["尚未执行引用锚定检查（缺少 anchors.json）。"]
    files = anchors.get("files") or []
    if not files:
        return ["repo/ 下没有扫描到代码或配置文件（.py / .ipynb / .yaml / .yml）。"]
    lines = [
        "| 文件 | 行数 | 锚点 | 章节 | 公式 | 表格/图/算法 | 状态标记 |",
        "|---|---:|---:|---:|---:|---:|---|",
    ]
    for f in files:
        a = f.get("anchors") or {}
        tags = f.get("tags") or {}
        tag_text = "、".join(f"{k}×{v}" for k, v in tags.items()) if tags else "—"
        lines.append(
            "| `{path}` | {lines} | {total} | {sec} | {eq} | {tbfga} | {tags} |".format(
                path=_cell(f.get("path", ""), 80),
                lines=f.get("lines", 0),
                total=f.get("total", 0),
                sec=a.get("section", 0),
                eq=a.get("eq", 0),
                tbfga=(a.get("table", 0) + a.get("figure", 0) + a.get("algorithm", 0) + a.get("appendix", 0)),
                tags=_cell(tag_text, 80),
            )
        )
    return lines


def generate_report(workdir: str | Path) -> dict:
    """生成 REPORT.md 与 report.json，返回结构化摘要。"""
    wd = Path(workdir)
    paper = read_json(wd / "paper.json")
    if not paper:
        raise Paper2CodeError(f"缺少 paper.json，无法生成报告：{wd}", "missing_paper")

    title = clean_inline(str(paper.get("title") or "（未知标题）"))
    authors = paper.get("authors") or []
    arxiv_id = paper.get("arxiv_id") or ""
    abs_url = paper.get("abs_url") or ""
    published = (paper.get("published") or "")[:10]
    categories = paper.get("categories") or []
    extraction = paper.get("extraction") or {}
    method = extraction.get("method") or "unknown"
    method_label = extraction.get("label") or method
    struct = paper.get("structure") or {}
    sections = struct.get("sections") or []
    official_code = paper.get("official_code") or []

    audit_items, audit_check, audit_stale = _load_audit(wd)
    anchors = read_json(wd / "anchors.json")
    run = read_json(wd / "run.json")
    checks = _normalize_checks(wd)
    contribution = ""
    if (wd / "contribution.md").is_file():
        contribution = read_text(wd / "contribution.md").strip()
    elif (wd / "REPRODUCTION_NOTES.md").is_file():
        pass

    # ---- 核验状态汇总 ----
    audit_passed = None
    if audit_check is not None:
        audit_passed = bool(audit_check.get("passed")) and not audit_stale
    elif audit_items:
        audit_passed = None  # 有审计但未运行检查

    anchors_passed = bool(anchors.get("passed")) if anchors else None
    run_passed = bool(run.get("passed")) if run else None
    checks_summary = None
    checks_failed = False
    if checks is not None:
        match_n = sum(1 for c in checks if c["status"] == "match")
        mismatch_n = sum(1 for c in checks if c["status"] == "mismatch")
        not_run_n = sum(1 for c in checks if c["status"] == "not_run")
        checks_failed = mismatch_n > 0
        checks_summary = {"total": len(checks), "match": match_n, "mismatch": mismatch_n, "not_run": not_run_n}

    overall_status = (
        "passed"
        if (audit_passed is True and anchors_passed is True and run_passed is True and not checks_failed)
        else "needs_attention"
    )

    md: list[str] = []
    add = md.append

    add(f"# 复现报告：{title}")
    add("")
    add("| 项目 | 内容 |")
    add("|---|---|")
    add(f"| 论文 | {_cell(title)} |")
    add(f"| 作者 | {_cell(_fmt_author(authors))} |")
    if arxiv_id:
        add(f"| arXiv | [{_cell(arxiv_id)}]({abs_url}) · 发表 {_cell(published)} · 分类 {_cell(', '.join(categories[:4]))} |")
    elif paper.get("pdf_url"):
        add(f"| 来源 | {_cell(paper.get('pdf_url'))} |")
    else:
        add(f"| 来源 | 本地文件：{_cell((extraction.get('local_path') or '—'))} |")
    add(f"| 正文抽取方式 | {_cell(method_label)}（{extraction.get('body_chars', 0)} 字符） |")
    add(f"| 结构 | {len(sections)} 个章节 · {len(struct.get('equations') or [])} 条编号公式 · {len(struct.get('tables') or [])} 个表格块 · {len(struct.get('figures') or [])} 张图 · {len(struct.get('algorithms') or [])} 个算法框 |")
    if official_code:
        links = "、".join(f"<{c.get('url')}>" for c in official_code[:4] if c.get("url"))
        add(f"| 论文提及的代码仓库（自动抽取，供核对） | {_cell(links, 200)} |")
    add("")

    # ---- 1. 复现范围 ----
    add("## 1. 复现范围与核心贡献")
    add("")
    if contribution:
        body = re.sub(r"^#\s+.*\n+", "", contribution).strip()
        add(body)
    else:
        add("（未提供 `contribution.md`：建议在生成代码前写明论文类型、一句话核心贡献、最小实现范围与明确不实现的内容。）")
    add("")
    add("### 生成文件清单")
    add("")
    md.extend(_file_table(anchors))
    add("")

    # ---- 2. 决策溯源表 ----
    add("## 2. 实现决策溯源表")
    add("")
    add("下表逐条列出 `audit.json` 中的实现决策及其论文依据；引文核验由 `paper2code_audit_check` 对照 `paper.md` 完成。")
    add("")
    if audit_stale:
        add("> ⚠ `audit.json` 在最近一次 `audit-check` 之后被修改，引文核验结果可能已过期，请重新运行 `paper2code_audit_check`。")
        add("")
    if not audit_items:
        add("（尚未提供 `audit.json`：未进行歧义审计。）")
        add("")
    else:
        add("| # | 类别 | 审计项 | 状态 | 实现决策 | 论文依据（章节 + 原文引文） | 引文核验 | 备选 / 假设 |")
        add("|---|---|---|---|---|---|---|---|")
        for it in audit_items:
            add(
                "| {id} | {cat} | {item} | {status} | {decision} | {evidence} | {verify} | {alt} |".format(
                    id=_cell(it.get("id", ""), 24),
                    cat=_cell(CATEGORY_CN.get(it.get("category", ""), it.get("category", ""))),
                    item=_cell(it.get("item") or "—", 60),
                    status=_cell(it.get("status", "")),
                    decision=_cell(it.get("decision", ""), 160),
                    evidence=_evidence_cell(it),
                    verify=_verify_cell(it),
                    alt=_alt_assumption_cell(it),
                )
            )
        add("")

    # ---- 3. 未指定项 ----
    add("## 3. 未指定与部分指定项汇总")
    add("")
    pending = [it for it in audit_items if it.get("status") in ("UNSPECIFIED", "PARTIALLY_SPECIFIED")]
    if pending:
        add("这些条目在论文中没有完整规定，实现采用了默认选择或推断；它们是最需要人工复核或对照官方代码的部分。")
        add("")
        add("| # | 类别 | 审计项 | 状态 | 我们的选择 | 假设依据 | 备选方案 |")
        add("|---|---|---|---|---|---|---|")
        for it in pending:
            add(
                "| {id} | {cat} | {item} | {status} | {decision} | {assumption} | {alts} |".format(
                    id=_cell(it.get("id", ""), 24),
                    cat=_cell(it.get("category", "")),
                    item=_cell(it.get("item") or "—", 60),
                    status=_cell(it.get("status", "")),
                    decision=_cell(it.get("decision", ""), 180),
                    assumption=_cell(it.get("assumption") or "—", 180),
                    alts=_cell("；".join(it.get("alternatives") or []) or "—", 180),
                )
            )
        add("")
    else:
        add("未发现 UNSPECIFIED / PARTIALLY_SPECIFIED 条目。" if audit_items else "（尚未提供 `audit.json`。）")
        add("")

    # ---- 4. 引用锚定 ----
    add("## 4. 引用锚定审计")
    add("")
    if anchors:
        s = anchors.get("summary") or {}
        by_type = s.get("by_type") or {}
        tags = s.get("tags") or {}
        add(f"- 扫描代码/配置文件：{s.get('files_scanned', 0)} 个；含引用锚点：{s.get('files_with_anchors', 0)} 个；覆盖率：**{float(s.get('coverage', 0)) * 100:.1f}%**（阈值 {float(s.get('min_coverage', 0)) * 100:.0f}%）")
        add(
            "- 锚点总数：{total}（章节 {section} · 公式 {eq} · 表格 {table} · 图 {figure} · 算法 {algorithm} · 附录 {appendix} · arXiv {arxiv}）".format(
                total=s.get("total_anchors", 0),
                section=by_type.get("section", 0),
                eq=by_type.get("eq", 0),
                table=by_type.get("table", 0),
                figure=by_type.get("figure", 0),
                algorithm=by_type.get("algorithm", 0),
                appendix=by_type.get("appendix", 0),
                arxiv=by_type.get("arxiv", 0),
            )
        )
        tag_text = "、".join(f"`[{k}]` × {v}" for k, v in tags.items()) if tags else "无"
        add(f"- 不确定性 / 来源标记：{tag_text}")
        unanchored = anchors.get("unanchored_files") or []
        if unanchored:
            add("- 未锚定文件：" + "、".join(f"`{p}`" for p in unanchored[:12]) + (" 等" if len(unanchored) > 12 else ""))
        else:
            add("- 未锚定文件：无")
        dangling = anchors.get("dangling_anchors") or []
        if dangling:
            shown = "、".join(f"`{d.get('file')}` 的 §{d.get('ref')}" for d in dangling[:10])
            add(f"- ⚠ 悬空章节锚点（引用了论文中不存在的章节）：{shown}" + (" 等" if len(dangling) > 10 else ""))
        elif s.get("validated_against_paper"):
            add("- 悬空章节锚点：无（全部章节引用均存在于论文结构中）")
        else:
            add("- 悬空章节锚点：未校验（缺少 paper.json）")
        add(f"- 锚定检查结论：**{'通过' if anchors.get('passed') else '未通过'}**")
    else:
        add("尚未执行引用锚定检查（缺少 `anchors.json`）。")
    add("")

    # ---- 5. 运行与数值核对 ----
    add("## 5. 运行与数值核对")
    add("")
    add("### 5.1 运行验证")
    add("")
    if run:
        add(f"- 命令：`{clean_inline(str(run.get('command', '')))}`")
        if run.get("setup_command"):
            add(f"- 前置安装命令：`{clean_inline(str(run.get('setup_command')))}`")
        if run.get("skipped"):
            add("- 结果：**未执行主命令**（前置安装命令失败）")
        else:
            state = "通过" if run.get("passed") else ("超时" if run.get("timed_out") else "失败")
            add(f"- 结果：**{state}** · 退出码 {run.get('exit_code')} · 耗时 {run.get('duration_sec', 0)}s · 超时上限 {run.get('timeout_sec', '—')}s")
        if run.get("log_file"):
            try:
                rel_log = Path(run["log_file"]).resolve().relative_to(wd.resolve()).as_posix()
            except Exception:
                rel_log = str(run.get("log_file"))
            add(f"- 日志：`{rel_log}`")
        setup_rec = run.get("setup")
        if setup_rec:
            add(f"- 安装命令：{'通过' if setup_rec.get('passed') else '失败'}（退出码 {setup_rec.get('exit_code')}，耗时 {setup_rec.get('duration_sec', 0)}s）")
        hints = run.get("hints") or []
        if hints:
            add("- 诊断提示：")
            for h in hints:
                add(f"  - {h}")
        tail = (run.get("output_tail") or "").strip()
        add("")
        add("输出尾部：")
        add("")
        add("~~~~text")
        add(tail[-3000:] if tail else "（无输出）")
        add("~~~~")
    else:
        add("尚未执行运行验证（缺少 `run.json`）：建议在 `repo/` 下运行最小可运行入口（如 `python smoke_test.py`）。")
    add("")

    add("### 5.2 数值核对")
    add("")
    if checks_summary:
        add(f"共 {checks_summary['total']} 项：一致 {checks_summary['match']} · 不一致 {checks_summary['mismatch']} · 未运行 {checks_summary['not_run']}。")
        add("")
        add("| 检查项 | 论文值 | 出处 | 本次运行观测值 | 结论 | 备注 |")
        add("|---|---|---|---|---|---|")
        status_cn = {"match": "一致 ✓", "mismatch": "不一致 ✗", "not_run": "未运行 —"}
        for c in checks:
            add(
                "| {name} | {pv} | {ps} | {ov} | {st} | {note} |".format(
                    name=_cell(c["name"], 60),
                    pv=_cell(c["paper_value"], 80),
                    ps=_cell(c["paper_source"], 60),
                    ov=_cell(c["observed_value"], 120),
                    st=status_cn[c["status"]],
                    note=_cell(c["note"], 100),
                )
            )
    else:
        add("未提供数值核对表。可选：在最小可运行入口中打印可对照论文的关键数值（如论文报告的某个中间量、损失值或形状），写入 `workdir/checks.json` 后重新生成报告。")
    add("")

    # ---- 6. 结论 ----
    add("## 6. 结论")
    add("")
    if audit_passed is True:
        s = (audit_check or {}).get("summary") or {}
        add(
            f"- 歧义审计：**通过 ✓** — 共 {s.get('total', len(audit_items))} 项；引文已验证 {s.get('verified_quotes', 0)} 条；"
            f"四类覆盖：{', '.join(s.get('covered_categories') or []) or '—'}；状态分布 "
            + "、".join(f"{k} {v}" for k, v in (s.get("by_status") or {}).items())
        )
    elif audit_check is not None:
        s = audit_check.get("summary") or {}
        reasons = []
        if audit_stale:
            reasons.append("核验结果已过期")
        if s.get("error_count"):
            reasons.append(f"{s['error_count']} 个错误")
        if s.get("missing_categories"):
            reasons.append("缺少类别：" + ", ".join(s["missing_categories"]))
        add(f"- 歧义审计：**未通过 ✗** — {'；'.join(reasons) or '见 audit_check.json'}")
    elif audit_items:
        add(f"- 歧义审计：**未检查** — 已有 {len(audit_items)} 项审计，但尚未运行 `paper2code_audit_check`")
    else:
        add("- 歧义审计：**未执行** — 缺少 `audit.json`")

    if anchors:
        s = anchors.get("summary") or {}
        add(
            f"- 引用锚定：**{'通过 ✓' if anchors_passed else '未通过 ✗'}** — 覆盖率 {float(s.get('coverage', 0)) * 100:.1f}%，"
            f"锚点 {s.get('total_anchors', 0)} 个，悬空锚点 {s.get('dangling_count', 0)} 处"
        )
    else:
        add("- 引用锚定：**未执行** — 缺少 `anchors.json`")

    if run:
        if run.get("passed"):
            add(f"- 运行验证：**通过 ✓** — `{clean_inline(str(run.get('command', '')))}`，退出码 0，耗时 {run.get('duration_sec', 0)}s")
        else:
            add(f"- 运行验证：**未通过 ✗** — 退出码 {run.get('exit_code')}，耗时 {run.get('duration_sec', 0)}s{'（超时）' if run.get('timed_out') else ''}")
    else:
        add("- 运行验证：**未执行** — 缺少 `run.json`")

    if checks_summary:
        if checks_failed:
            add(f"- 数值核对：**未通过 ✗** — {checks_summary['mismatch']} 项不一致（共 {checks_summary['total']} 项）")
        else:
            add(f"- 数值核对：**通过 ✓** — 一致 {checks_summary['match']} 项，未运行 {checks_summary['not_run']} 项")
    else:
        add("- 数值核对：未提供")

    add("")
    if overall_status == "passed":
        add("**综合状态：通过（代码与论文的一致性核验、引用锚定与最小可运行验证均通过）**")
    else:
        add("**综合状态：需关注（存在未通过或未执行的核验项，见下方局限与下一步）**")
    add("")

    # ---- 7. 局限与下一步 ----
    add("## 7. 局限与下一步")
    add("")
    limits: list[str] = []
    if method in ("pdf-pypdf", "local-pdf"):
        limits.append("论文正文来自 PDF 文本抽取：公式与表格的排版可能有损、编号可能缺失；引用公式或表格时请对照原文 PDF 核对。")
    elif method in ("latex-source", "local-tex"):
        limits.append("论文正文来自 LaTeX 源码重建：章节与公式编号按出现顺序重建，若与印刷版编号不一致请以 PDF 为准。")
    else:
        limits.append("论文正文来自 HTML（LaTeX 风格）转换：公式取自 MathML 的 LaTeX 源码，个别复杂排版（多列公式、跨页表格）可能不完整，关键处请对照原文。")

    if audit_check is not None:
        errs = audit_check.get("errors") or []
        if errs:
            codes: dict[str, int] = {}
            for e in errs:
                codes[e.get("code", "error")] = codes.get(e.get("code", "error"), 0) + 1
            detail = "、".join(f"{k}×{v}" for k, v in codes.items())
            limits.append(f"歧义审计存在 {len(errs)} 个错误（{detail}），请按 `audit_check.json` 的 errors 逐条修正。")
        warns = audit_check.get("warnings") or []
        if warns:
            limits.append(f"歧义审计有 {len(warns)} 条告警（如章节标注不一致、缺少备选方案等），详见 `audit_check.json` 的 warnings。")
        by_status = (audit_check.get("summary") or {}).get("by_status") or {}
        if by_status.get("UNSPECIFIED", 0) > 0:
            limits.append(
                f"有 {by_status['UNSPECIFIED']} 项 UNSPECIFIED：实现采用了报告中记录的默认选择；"
                "若论文作者发布了官方代码，建议对照官方实现复核这些选择。"
            )
        if audit_stale:
            limits.append("`audit.json` 已晚于 `audit_check.json` 被修改，请重新运行 `paper2code_audit_check`。")
    elif audit_items:
        limits.append("已写 `audit.json` 但尚未运行 `paper2code_audit_check`：引文真实性尚未核验。")
    else:
        limits.append("尚未提供 `audit.json`：没有进行歧义审计，代码中的未指定选择未被系统记录。")

    if anchors:
        unanchored = anchors.get("unanchored_files") or []
        if unanchored:
            limits.append(f"有 {len(unanchored)} 个代码文件没有任何引用锚点：" + "、".join(f"`{p}`" for p in unanchored[:6]))
        dangling = anchors.get("dangling_anchors") or []
        if dangling:
            limits.append(f"存在 {len(dangling)} 处悬空章节锚点（章节号不存在于论文中），请修正后再交付。")
    else:
        limits.append("尚未运行 `paper2code_anchor_check`：代码引用锚点的覆盖率未核验。")

    if run:
        if not run.get("passed"):
            limits.append("运行验证未通过：请查看 `logs/verify.log`（或 `logs/setup.log`）与第 5.1 节的输出尾部，修复后重新调用 `paper2code_verify`。")
    else:
        limits.append("尚未运行最小可运行验证：建议用 `paper2code_verify` 运行 `repo/` 下的入口脚本，确认代码在 CPU 玩具规模下可运行。")

    if checks is None:
        limits.append("未提供数值核对表（可选）：可将运行输出中可对照论文的数值写入 `checks.json`，报告会自动汇总一致 / 不一致项。")
    elif checks_failed:
        limits.append(f"数值核对有 {checks_summary['mismatch']} 项不一致：请检查是否因实现偏差、随机种子、数据子集或数值精度导致，并在 `checks.json` 的 note 中说明。")
    if checks_summary and checks_summary["not_run"] > 0:
        limits.append(f"数值核对有 {checks_summary['not_run']} 项标记为 not_run：如条件允许可补跑对应检查。")

    limits.append("本报告核验的是「实现与论文的一致性」与「最小可运行性」，不代表完整复现论文全部实验指标；数据集下载、完整训练与超参搜索不在本工具保证范围内。")

    for item in limits:
        add(f"- {item}")
    add("")

    report_md = "\n".join(md).rstrip() + "\n"
    report_path = write_text(wd / "REPORT.md", report_md)

    result = {
        "ok": True,
        "overall_status": overall_status,
        "report_path": str(report_path.resolve()),
        "report_json_path": str((wd / "report.json").resolve()),
        "checks": {
            "audit": {"passed": audit_passed, "stale": audit_stale, "items": len(audit_items)},
            "anchors": {"passed": anchors_passed, "summary": (anchors or {}).get("summary") if anchors else None},
            "run": {
                "passed": run_passed,
                "command": (run or {}).get("command") if run else None,
                "exit_code": (run or {}).get("exit_code") if run else None,
                "duration_sec": (run or {}).get("duration_sec") if run else None,
            },
            "numeric_checks": checks_summary,
        },
        "limitations_count": len(limits),
        "next_steps": (
            ["报告已生成且综合状态为通过：向用户汇报产物路径、核验结果与局限。"]
            if overall_status == "passed"
            else ["报告已生成但综合状态为“需关注”：优先修复第 7 节列出的可修复项，然后重新生成报告。"]
        ),
    }
    write_json(wd / "report.json", result)
    return result
