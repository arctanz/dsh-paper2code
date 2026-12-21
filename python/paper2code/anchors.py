"""生成代码的引用锚定扫描。

锚点约定（与技能文档一致）：
  §3.2 / §3.2, Eq. 4 / Sec. 3.1 / Section 3.1    章节锚点
  Eq. 4 / Eq. (4) / Equation 4                    公式锚点
  Table 2 / Tab. 2                                表格锚点
  Figure 1 / Fig. 1                               图锚点
  Algorithm 1                                     算法锚点
  Appendix A                                      附录锚点
  [UNSPECIFIED] / [PARTIALLY_SPECIFIED] /
  [ASSUMPTION] / [FROM_OFFICIAL_CODE]             状态标记

检查内容：
  - 扫描 repo/ 下的代码与配置（.py / .ipynb / .yaml / .yml）
  - 统计每个文件的锚点数、类型分布与状态标记数
  - 计算“含锚点的文件占比”（coverage）
  - 若 paper.json 可用，核对章节锚点是否指向论文中真实存在的章节（悬空锚点）
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from paper2code.common import (
    Paper2CodeError,
    normalize_section_ref,
    read_json,
    safe_float,
    write_json,
)

SCAN_EXTS = {".py", ".ipynb", ".yaml", ".yml"}
EXCLUDE_DIRS = {
    ".git", "__pycache__", ".venv", "venv", "env", "node_modules",
    ".ipynb_checkpoints", ".pytest_cache", ".mypy_cache", ".idea", ".vscode",
    "dist", "build", "paper2code_out",
}

RE_SECTION = re.compile(
    r"(?:§\s*(?P<sym>\d+(?:\.\d+)*|[A-Z](?:\.\d+)*|[A-Za-z]+)"
    r"|\bsec(?:tion)?s?\.?\s*(?P<num>\d+(?:\.\d+)*))",
    re.IGNORECASE,
)
RE_EQ = re.compile(r"\b(?:Eqs?\.?|Equations?)\s*\(?\d+(?:\.\d+)?[a-z]?\)?", re.IGNORECASE)
RE_TABLE = re.compile(r"\b(?:Table|Tab\.)\s*[A-Z]?\d+", re.IGNORECASE)
RE_FIGURE = re.compile(r"\b(?:Figure|Fig\.?)\s*\d+[a-z]?", re.IGNORECASE)
RE_ALGORITHM = re.compile(r"\b(?:Algorithm|Alg\.)\s*\d+", re.IGNORECASE)
RE_APPENDIX = re.compile(r"\bAppendix\s+[A-Z]\b")
RE_ARXIV = re.compile(r"arXiv:\s*\d{4}\.\d{4,5}", re.IGNORECASE)
RE_TAG = re.compile(r"\[(UNSPECIFIED|PARTIALLY_SPECIFIED|ASSUMPTION|FROM_OFFICIAL_CODE)\]")

_REF_NUMBER_RE = re.compile(r"^(?:\d+(?:\.\d+)*|[A-Z](?:\.\d+)*)$")


def _iter_repo_files(repo: Path) -> list[Path]:
    out: list[Path] = []
    for p in sorted(repo.rglob("*")):
        if not p.is_file():
            continue
        rel_parts = p.relative_to(repo).parts
        if any(part in EXCLUDE_DIRS or part.startswith(".") for part in rel_parts[:-1]):
            continue
        if any(part in EXCLUDE_DIRS for part in rel_parts):
            continue
        if p.suffix.lower() in SCAN_EXTS:
            out.append(p)
    return out


def _extract_text(path: Path) -> tuple[str, str]:
    """读取文件的可扫描文本，返回 (text, kind)。"""
    suffix = path.suffix.lower()
    if suffix == ".ipynb":
        try:
            nb = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError):
            return path.read_text(encoding="utf-8", errors="replace"), "notebook(raw)"
        chunks: list[str] = []
        for cell in nb.get("cells", []):
            if cell.get("cell_type") == "code":
                src = cell.get("source", "")
                chunks.append("".join(src) if isinstance(src, list) else str(src))
        return "\n".join(chunks), "notebook"
    return path.read_text(encoding="utf-8", errors="replace"), "code"


def _valid_ref_set(paper: dict | None) -> tuple[set[str], list[dict], bool]:
    """从 paper.json 构造合法的章节引用集合。"""
    if not paper:
        return set(), [], False
    struct = paper.get("structure") or {}
    sections = struct.get("sections") or []
    valid: set[str] = set()
    for sec in sections:
        sid = str(sec.get("id", "")).lower().strip()
        title = str(sec.get("title", "")).lower().strip()
        if sid:
            valid.add(sid)
            # 允许只写父编号：例如章节 3.2.1 存在，则 3.2 和 3 也合法
            parts = sid.split(".")
            for i in range(1, len(parts)):
                valid.add(".".join(parts[:i]))
        if title:
            valid.add(title)
    return valid, sections, True


def _is_valid_ref(ref: str, valid: set[str], sections: list[dict]) -> bool:
    r = normalize_section_ref(ref)
    if not r:
        return True
    if r in valid:
        return True
    # 带前导零等情况：3.02 → 3.2 不做处理；数字与字母混合形如 "a.1" 尝试小写
    if r.lower() in valid:
        return True
    # 标题包含匹配（如 §Method / §Experiments）
    if len(r) >= 4:
        for sec in sections:
            title = str(sec.get("title", "")).lower()
            if title and (r in title or title in r):
                return True
    return False


def scan_repo(repo_dir: str | Path, paper: dict | None = None, min_coverage: float = 0.8) -> dict:
    """扫描 repo_dir，返回锚定检查结果 dict（不写文件）。"""
    repo = Path(repo_dir)
    if not repo.is_dir():
        raise Paper2CodeError(
            f"找不到 repo 目录：{repo}。请先在 workdir/repo/ 下生成实现代码。",
            "missing_repo",
        )

    files = _iter_repo_files(repo)
    valid, sections, has_paper = _valid_ref_set(paper)

    records: list[dict] = []
    dangling: list[dict] = []
    total_anchors = 0
    by_type = {"section": 0, "eq": 0, "table": 0, "figure": 0, "algorithm": 0, "appendix": 0, "arxiv": 0}
    tag_counts: dict[str, int] = {}

    for path in files:
        text, kind = _extract_text(path)
        if not text.strip():
            continue
        rel = path.relative_to(repo).as_posix()

        sec_matches = list(RE_SECTION.finditer(text))
        eq_matches = list(RE_EQ.finditer(text))
        table_matches = list(RE_TABLE.finditer(text))
        fig_matches = list(RE_FIGURE.finditer(text))
        algo_matches = list(RE_ALGORITHM.finditer(text))
        app_matches = list(RE_APPENDIX.finditer(text))
        arxiv_matches = list(RE_ARXIV.finditer(text))

        counts = {
            "section": len(sec_matches),
            "eq": len(eq_matches),
            "table": len(table_matches),
            "figure": len(fig_matches),
            "algorithm": len(algo_matches),
            "appendix": len(app_matches),
            "arxiv": len(arxiv_matches),
        }
        file_total = sum(counts.values())
        for k, v in counts.items():
            by_type[k] += v

        tags = RE_TAG.findall(text)
        file_tags: dict[str, int] = {}
        for t in tags:
            file_tags[t] = file_tags.get(t, 0) + 1
            tag_counts[t] = tag_counts.get(t, 0) + 1

        # 章节引用合法性
        refs: list[str] = []
        for m in sec_matches:
            ref = m.group("sym") or m.group("num") or ""
            ref = ref.strip().strip(".,;:)]}")
            if not ref:
                continue
            refs.append(ref)
            if has_paper and not _is_valid_ref(ref, valid, sections):
                dangling.append({"file": rel, "ref": ref, "raw": m.group(0).strip()})

        # 附录锚点（Appendix A）：同样核对论文是否存在该附录章节
        for m in app_matches:
            letter = re.search(r"\bAppendix\s+([A-Z])\b", m.group(0))
            if not letter:
                continue
            ref = letter.group(1)
            refs.append(ref)
            if has_paper and not _is_valid_ref(ref, valid, sections):
                dangling.append({"file": rel, "ref": ref, "raw": m.group(0).strip()})

        # 论文展平后的锚点计数：section 已含 "Sec." 形式；把 Eq./Table 等里的 "Table" 不重复计
        lines = text.count("\n") + 1
        records.append({
            "path": rel,
            "kind": kind,
            "lines": lines,
            "chars": len(text),
            "anchors": counts,
            "total": file_total,
            "refs": refs[:60],
            "tags": file_tags,
            "has_anchor": file_total > 0,
        })
        total_anchors += file_total

    files_scanned = len(records)
    files_with_anchors = sum(1 for r in records if r["has_anchor"])
    coverage = (files_with_anchors / files_scanned) if files_scanned else 0.0
    unanchored = [r["path"] for r in records if not r["has_anchor"]]

    min_coverage = safe_float(min_coverage, 0.8, 0.0, 1.0)
    passed = (
        files_scanned > 0
        and coverage >= min_coverage - 1e-9
        and total_anchors >= 1
        and len(dangling) == 0
    )
    summary = {
        "files_scanned": files_scanned,
        "files_with_anchors": files_with_anchors,
        "coverage": round(coverage, 4),
        "min_coverage": min_coverage,
        "total_anchors": total_anchors,
        "by_type": by_type,
        "tags": tag_counts,
        "dangling_count": len(dangling),
        "validated_against_paper": has_paper,
    }
    return {
        "ok": True,
        "passed": passed,
        "repo_dir": str(repo.resolve()),
        "summary": summary,
        "unanchored_files": unanchored,
        "dangling_anchors": dangling[:50],
        "files": records,
    }


def run_anchor_check(workdir: str | Path, min_coverage: float = 0.8, repo_dir: str | Path | None = None) -> dict:
    """扫描 <workdir>/repo（或指定 repo_dir），写出 anchors.json，返回结果 dict。"""
    wd = Path(workdir)
    paper = read_json(wd / "paper.json")
    repo = Path(repo_dir) if repo_dir else (wd / "repo")
    result = scan_repo(repo, paper=paper, min_coverage=min_coverage)
    if not paper:
        result["warnings"] = ["未找到 paper.json：跳过章节锚点的存在性校验（悬空锚点检查已禁用）"]
    result["next_steps"] = (
        ["引用锚定检查通过。继续调用 paper2code_verify 运行 repo/ 下的最小可运行入口。"]
        if result["passed"]
        else [
            "按 unanchored_files 为缺少锚点的文件补充 §章节 / Eq. 等引用注释，"
            "按 dangling_anchors 修正引用了不存在章节的锚点（合法章节见 paper.json 的 structure.sections），"
            "然后重新调用 paper2code_anchor_check。",
        ]
    )
    write_json(wd / "anchors.json", result)
    return result
