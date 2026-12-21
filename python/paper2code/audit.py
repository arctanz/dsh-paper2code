"""歧义审计（audit.json）校验与引文核验。

audit.json 约定格式：
{
  "items": [
    {
      "id": "A1",
      "category": "architecture" | "training" | "data" | "evaluation" | "other",
      "item": "被审计的实现细节（可选）",
      "status": "SPECIFIED" | "PARTIALLY_SPECIFIED" | "UNSPECIFIED",
      "decision": "我们采用的实现决策",
      "evidence": {"section": "3.1", "quote": "论文原句"},   # SPECIFIED / PARTIALLY_SPECIFIED 必填
      "assumption": "推断依据（PARTIALLY / UNSPECIFIED 时说明）",
      "alternatives": ["备选 1", "备选 2"]                    # UNSPECIFIED 建议至少 1 个
    }
  ]
}

校验规则：
  - SPECIFIED / PARTIALLY_SPECIFIED：必须提供原文引文，且引文必须真实出现在论文全文中
    （先精确匹配，再做忽略排版差异的宽松匹配）；引文过短（<12 个有效字符）视为不合格。
  - 若提供了 evidence.section，则核对引文实际所在章节是否与标注一致，不一致给出告警。
  - 依据为官方代码时可用 evidence = {"source": "official_code", "url": "..."} 代替引文。
  - UNSPECIFIED：不要求引文；要求 decision 写明默认选择，并建议给出 alternatives。
  - architecture / training / data / evaluation 四类都必须至少覆盖 1 条。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from paper2code.common import (
    ALL_CATEGORIES,
    CATEGORIES,
    STATUSES,
    Paper2CodeError,
    QuoteIndex,
    clean_inline,
    excerpt,
    match_sections,
    read_json,
    read_text,
    write_json,
)
from paper2code.structure import extract_sections


def _as_list(value: Any) -> list:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        return [value] if value.strip() else []
    return [value]


def _normalize_alternatives(value: Any) -> list[str]:
    return [clean_inline(str(v)) for v in _as_list(value) if str(v).strip()]


def run_audit_check(workdir: str | Path) -> dict:
    """校验 workdir/audit.json 并写出 audit_check.json，返回检查结果 dict。"""
    wd = Path(workdir)
    paper_json = read_json(wd / "paper.json")
    if not paper_json:
        raise Paper2CodeError(f"缺少 paper.json，请先调用 paper2code_fetch：{wd}", "missing_paper")
    paper_md_path = wd / "paper.md"
    if not paper_md_path.is_file():
        raise Paper2CodeError(f"缺少 paper.md，请重新调用 paper2code_fetch：{wd}", "missing_paper")
    paper_md = read_text(paper_md_path)

    audit_path = wd / "audit.json"
    raw = read_json(audit_path)
    if raw is None:
        raise Paper2CodeError(
            f"缺少或无法解析 audit.json：{audit_path}。请先按技能说明写出歧义审计（四类各至少 1 条）。",
            "missing_audit",
        )

    if isinstance(raw, dict):
        items_in = raw.get("items")
    elif isinstance(raw, list):
        items_in = raw
    else:
        items_in = None
    if not isinstance(items_in, list) or not items_in:
        raise Paper2CodeError(
            "audit.json 必须是非空列表，或形如 {\"items\": [...]} 的对象。",
            "invalid_audit",
        )

    sections = extract_sections(paper_md)
    index = QuoteIndex(sections, paper_md)
    sec_by_id = {str(s.get("id", "")).lower(): s for s in sections}

    errors: list[dict] = []
    warnings: list[dict] = []
    results: list[dict] = []
    seen_ids: set[str] = set()

    def err(item_id: str, code: str, message: str) -> None:
        errors.append({"id": item_id, "code": code, "message": message})

    def warn(item_id: str, code: str, message: str) -> None:
        warnings.append({"id": item_id, "code": code, "message": message})

    for idx, item in enumerate(items_in, start=1):
        if not isinstance(item, dict):
            err(f"#{idx}", "invalid_item", "列表项必须是对象")
            continue
        item_id = clean_inline(str(item.get("id") or f"A{idx:02d}"))
        if item_id in seen_ids:
            warn(item_id, "duplicate_id", f"id 重复：{item_id}")
        seen_ids.add(item_id)

        category = clean_inline(str(item.get("category", ""))).lower()
        status = clean_inline(str(item.get("status", ""))).upper().replace("-", "_").replace(" ", "_")
        decision = clean_inline(str(item.get("decision", "")))
        topic = clean_inline(str(item.get("item") or item.get("detail") or item.get("name") or ""))
        assumption = clean_inline(str(item.get("assumption") or item.get("reason") or ""))
        alternatives = _normalize_alternatives(item.get("alternatives") or item.get("alternative"))
        evidence = item.get("evidence") if isinstance(item.get("evidence"), dict) else {}

        record: dict[str, Any] = {
            "id": item_id,
            "item": topic,
            "category": category,
            "status": status,
            "decision": decision,
            "assumption": assumption,
            "alternatives": alternatives,
            "evidence_source": clean_inline(str(evidence.get("source") or "paper")),
            "evidence_section": clean_inline(str(evidence.get("section") or "")),
            "quote": clean_inline(str(evidence.get("quote") or "")),
            "quote_verified": None,
            "quote_method": None,
            "section_match": None,
            "found_in_sections": [],
            "issues": [],
        }

        if category not in ALL_CATEGORIES:
            err(item_id, "invalid_category", f"category 必须是 {list(CATEGORIES)} 之一（或 other），实际为 {category!r}")
        if status not in STATUSES:
            err(item_id, "invalid_status", f"status 必须是 {list(STATUSES)} 之一，实际为 {status!r}")
        if not decision:
            err(item_id, "missing_decision", "缺少 decision：请写明你采用的实现选择或默认值")

        if not topic:
            warn(item_id, "missing_item_name", "建议填写 item 字段（被审计的实现细节名称，便于阅读报告）")

        if status in ("SPECIFIED", "PARTIALLY_SPECIFIED"):
            if record["evidence_source"] == "official_code":
                url = clean_inline(str(evidence.get("url") or ""))
                record["evidence_url"] = url
                if not url:
                    err(item_id, "missing_official_code_url", "evidence.source=official_code 时必须提供 evidence.url")
                if not record["evidence_section"]:
                    record["evidence_section"] = "official_code"
            else:
                quote = record["quote"]
                if not quote:
                    err(
                        item_id,
                        "missing_quote",
                        f"{status} 必须提供 evidence.quote（从 paper.md 原样复制的连续原文片段）",
                    )
                else:
                    check = index.check(quote)
                    record["quote_verified"] = bool(check["verified"])
                    record["quote_method"] = check["method"]
                    record["found_in_sections"] = check["sections"]
                    if not check["verified"]:
                        reason = check["reason"]
                        msg = (
                            "引文过短：请引用至少 12 个有效字符的完整原文片段"
                            if reason == "quote_too_short"
                            else "引文未在论文原文中检出：请确认是逐字复制的连续片段（不要改写、拼接或翻译）"
                        )
                        err(item_id, "unverified_quote", f"{msg}；quote=“{excerpt(quote, 100)}”")
                    else:
                        cited = record["evidence_section"]
                        if cited:
                            if check["sections"]:
                                ok = match_sections(cited, check["sections"], sections)
                                record["section_match"] = ok
                                if not ok:
                                    found = "、".join(f"§{s}" for s in check["sections"][:5])
                                    warn(
                                        item_id,
                                        "section_mismatch",
                                        f"标注章节 §{cited} 与引文实际所在章节不一致（实际位于 {found}）",
                                    )
                            else:
                                record["section_match"] = None
                                warn(
                                    item_id,
                                    "section_unlocatable",
                                    f"引文未定位到具体章节（可能跨越章节边界），标注章节为 §{cited}",
                                )
                        else:
                            warn(item_id, "missing_section", "SPECIFIED / PARTIALLY_SPECIFIED 建议填写 evidence.section（引文所在章节编号）")
            if status == "PARTIALLY_SPECIFIED" and not assumption:
                warn(item_id, "missing_assumption", "PARTIALLY_SPECIFIED 建议在 assumption 中说明论文歧义点与你的推断依据")
        elif status == "UNSPECIFIED":
            if not alternatives:
                warn(item_id, "no_alternatives", "UNSPECIFIED 建议在 alternatives 中列出至少 1 个常见备选方案")
            if record["quote"]:
                check = index.check(record["quote"])
                record["quote_verified"] = bool(check["verified"])
                record["quote_method"] = check["method"]
                record["found_in_sections"] = check["sections"]
                if not check["verified"]:
                    warn(item_id, "unspecified_quote_not_found", "UNSPECIFIED 项附带的引文未在原文中检出（该字段对 UNSPECIFIED 非必需）")

        results.append(record)

    # 汇总
    by_status = {s: 0 for s in STATUSES}
    by_category = {c: 0 for c in ALL_CATEGORIES}
    verified = 0
    unverified = 0
    for r in results:
        if r["status"] in by_status:
            by_status[r["status"]] += 1
        if r["category"] in by_category:
            by_category[r["category"]] += 1
        if r["quote_verified"] is True:
            verified += 1
        elif r["quote_verified"] is False:
            unverified += 1

    missing_categories = [c for c in CATEGORIES if by_category.get(c, 0) == 0]
    for c in missing_categories:
        errors.append({
            "id": "",
            "code": "missing_category",
            "message": f"类别 {c} 没有任何审计项；四类（architecture/training/data/evaluation）每类至少 1 条",
        })

    passed = len(errors) == 0
    summary = {
        "total": len(results),
        "by_status": by_status,
        "by_category": {c: by_category[c] for c in ALL_CATEGORIES if by_category[c] > 0},
        "verified_quotes": verified,
        "unverified_quotes": unverified,
        "covered_categories": [c for c in CATEGORIES if by_category.get(c, 0) > 0],
        "missing_categories": missing_categories,
        "error_count": len(errors),
        "warning_count": len(warnings),
    }
    out = {
        "ok": True,
        "passed": passed,
        "summary": summary,
        "errors": errors,
        "warnings": warnings,
        "items": results,
    }
    write_json(wd / "audit_check.json", out)
    out["next_steps"] = (
        ["歧义审计通过。继续在 repo/ 下生成带引用锚点的实现代码，然后调用 paper2code_anchor_check。"]
        if passed
        else ["按 errors 逐条修正 audit.json（引文须逐字复制自 paper.md，类别须覆盖四类），然后重新调用 paper2code_audit_check。"]
    )
    return out
