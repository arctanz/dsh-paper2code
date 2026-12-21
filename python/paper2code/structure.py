"""论文结构抽取：章节、编号公式、表格、图、算法。

输入统一为 Markdown 风格文本：
  - arXiv HTML / ar5iv / 本地 Markdown：`## 3.1 Method` 形式的标题
  - LaTeX 源码转换：由 tex 解析器生成的 `## N Title`
  - PDF 兜底：由 pdf 解析器为编号行补上 `## `
"""

from __future__ import annotations

import re
from pathlib import Path

from paper2code.common import clean_inline, excerpt, slugify, write_json, write_text

HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
APPENDIX_RE = re.compile(r"^Appendix\s+([A-Z])(?:\.(\d+))?\b[.:]?\s*(.*)$", re.I)
NUMBERED_RE = re.compile(r"^((?:\d+|[A-Za-z])(?:\.\d+)*)\.?\s+(.+)$")
REFERENCES_TITLES = {"references", "bibliography", "reference"}


def parse_heading(text: str) -> tuple[str, str, str]:
    """解析标题文本，返回 (id, title, kind)。

    kind ∈ {"body", "abstract", "references", "appendix"}
    """
    raw = clean_inline(text)
    low = raw.lower().strip(" .:")

    if low in ("abstract", "summary"):
        return "abstract", "Abstract", "abstract"
    if low in REFERENCES_TITLES:
        return "references", "References", "references"

    m = APPENDIX_RE.match(raw)
    if m:
        letter = m.group(1).upper()
        sub = m.group(2)
        sid = f"{letter}.{sub}" if sub else letter
        title = (m.group(3) or "").strip() or raw
        return sid, title, "appendix"

    m = NUMBERED_RE.match(raw)
    if m and len(raw) <= 160:
        sid, title = m.group(1), m.group(2).strip()
        # 附录小写字母编号（A.1）统一成大写
        if sid[0].isalpha():
            sid = sid[0].upper() + sid[1:]
            kind = "appendix"
        else:
            kind = "body"
        return sid, title, kind

    return slugify(raw, 24, 4), raw, "body"


def extract_sections(markdown: str) -> list[dict]:
    """把 Markdown 文本切成章节列表（含正文内容与字符区间）。"""
    lines = markdown.split("\n")
    sections: list[dict] = []
    used_ids: dict[str, int] = {}
    current: dict | None = None

    def close(end_pos: int) -> None:
        nonlocal current
        if current is None:
            return
        content = "\n".join(current.pop("_lines")).strip()
        current["content"] = content
        current["char_end"] = end_pos
        current["chars"] = len(content)
        current["preview"] = excerpt(content, 220)
        sections.append(current)
        current = None

    pos = 0
    for line in lines:
        line_start = pos
        pos += len(line) + 1  # +1 为换行符
        m = HEADING_RE.match(line)
        if m:
            level = len(m.group(1))
            heading_text = clean_inline(m.group(2))
            if level == 1 and not sections and current is None:
                # 文档大标题，不作为章节
                continue
            close(line_start)
            sid, title, kind = parse_heading(heading_text)
            if sid in used_ids:
                used_ids[sid] += 1
                sid = f"{sid}-{used_ids[sid]}"
            else:
                used_ids[sid] = 1
            current = {
                "id": sid,
                "title": title,
                "heading": heading_text,
                "level": level,
                "kind": kind,
                "char_start": line_start,
                "char_end": len(markdown),
                "content": "",
                "chars": 0,
                "preview": "",
                "_lines": [],
            }
        elif current is not None:
            current["_lines"].append(line)
    close(len(markdown))
    return sections


def _find_section(pos: int, sections: list[dict]) -> dict | None:
    """根据字符偏移定位所在章节。"""
    for sec in sections:
        if sec["char_start"] <= pos < sec["char_end"]:
            return sec
    return None


def _clean_latex(body: str) -> str:
    """清理公式体中的标签命令，压缩空白。"""
    s = re.sub(r"\\label\{[^{}]*\}", "", body)
    s = re.sub(r"\\tag\{([^{}]*)\}", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _merge_adjacent_display_math(markdown: str) -> str:
    """把同一行里相邻的多个 $$...$$ 合并为一个公式块（HTML 中多列公式会被拆成多个 math）。"""
    pattern = re.compile(r"\$\$([^$\n]+?)\$\$[ \t]+\$\$([^$\n]+?)\$\$")
    for _ in range(8):
        new = pattern.sub(lambda m: f"$${m.group(1)} \\\\ {m.group(2)}$$", markdown)
        if new == markdown:
            break
        markdown = new
    return markdown


def extract_equations(markdown: str, sections: list[dict]) -> tuple[list[dict], int]:
    """抽取带编号公式，返回 (编号公式列表, 未编号公式数量)。"""
    markdown = _merge_adjacent_display_math(markdown)
    found: list[dict] = []
    seen: set[str] = set()
    unnumbered = 0

    def add(number: str, latex: str, pos: int, kind: str) -> None:
        num = str(number).strip().lower()
        if not num or num in seen:
            return
        latex = _clean_latex(latex)
        if not latex:
            return
        sec = _find_section(pos, sections)
        seen.add(num)
        found.append({
            "number": num,
            "latex": latex[:600],
            "section": sec["id"] if sec else "",
            "kind": kind,
        })

    # 1) $$ ... $$ [ (N) ] 以及 \tag{N}
    for m in re.finditer(r"\$\$(.+?)\$\$[ \t]*(?:\((\d+[a-z]?)\))?", markdown, re.S):
        body, paren_num = m.group(1), m.group(2)
        tag = re.search(r"\\tag\{([^{}]+)\}", body)
        if tag:
            add(tag.group(1), body, m.start(), "display")
        elif paren_num:
            add(paren_num, body, m.start(), "display")
        else:
            unnumbered += 1

    # 2) 单独成行的 $ ... $ (N)
    for m in re.finditer(r"^[ \t]*\$\s*([^$\n]{2,300})\$\s*\((\d+[a-z]?)\)\s*$", markdown, re.M):
        add(m.group(2), m.group(1), m.start(), "inline-display")

    # 3) PDF 抽取常见的行尾编号：公式 (N)
    eq_chars = set("=+∑∏∫_^{}\\√∞≈≤≥×÷·")
    for m in re.finditer(r"^(.{2,240}?)\s+\((\d+[a-z]?)\)\s*$", markdown, re.M):
        body, num = m.group(1), m.group(2)
        if body.lstrip().lower().startswith(("table", "figure", "algorithm", "see ")):
            continue
        if not any(c in body for c in eq_chars):
            continue
        add(num, body, m.start(), "line")

    def sort_key(item: dict):
        num = item["number"]
        m = re.match(r"(\d+)([a-z]?)", num)
        if m:
            return (0, int(m.group(1)), m.group(2), num)
        return (1, 0, "", num)

    found.sort(key=sort_key)
    return found, unnumbered


def extract_tables(markdown: str, sections: list[dict]) -> list[dict]:
    """抽取表格标题与位置（Markdown 管道表 / Table N: 标题）。"""
    results: dict[str, dict] = {}

    def add(label: str, caption: str, pos: int, has_body: bool) -> None:
        key = label.lower().replace(" ", "")
        if key in results:
            if has_body and not results[key]["has_body"]:
                results[key]["has_body"] = True
                results[key]["pos"] = pos
            return
        sec = _find_section(pos, sections)
        results[key] = {
            "label": label,
            "caption": clean_inline(caption)[:400],
            "section": sec["id"] if sec else "",
            "has_body": has_body,
            "pos": pos,
        }

    # Table N: caption
    for m in re.finditer(r"(?:^|\n)[ \t]*(Table|Tab\.)\s*(\d+)\s*[:.]\s*([^\n]{3,300})", markdown):
        add(f"Table {m.group(2)}", m.group(3), m.start(), False)

    # Markdown 管道表（向前找最近 6 行的 Table 标题）
    lines = markdown.split("\n")
    offsets: list[int] = []
    pos = 0
    for line in lines:
        offsets.append(pos)
        pos += len(line) + 1
    i = 0
    while i < len(lines):
        if lines[i].lstrip().startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|?[\s:|-]+\|[\s:|-]*$", lines[i + 1]):
            start_line = i
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                i += 1
            label = None
            caption = ""
            for j in range(max(0, start_line - 6), start_line):
                m = re.search(r"(Table|Tab\.)\s*(\d+)\s*[:.]\s*(.*)", lines[j])
                if m:
                    label = f"Table {m.group(2)}"
                    caption = m.group(3)
                    break
            if label is None:
                label = f"Table @L{start_line + 1}"
                caption = "(无标题管道表)"
            # 用表格块起点回溯标题的位置，保证 section 归属正确
            add(label, caption, offsets[max(0, start_line - 1)], True)
        else:
            i += 1

    items = sorted(results.values(), key=lambda r: r["pos"])
    for item in items:
        item.pop("pos", None)
    return items


def extract_figures(markdown: str, sections: list[dict]) -> list[dict]:
    """抽取图标题。"""
    results: dict[str, dict] = {}
    for m in re.finditer(r"(?:^|\n)[ \t]*(Figure|Fig\.?)\s*(\d+)\s*[:.]\s*([^\n]{3,300})", markdown):
        label = f"Figure {m.group(2)}"
        if label in results:
            continue
        sec = _find_section(m.start(), sections)
        results[label] = {
            "label": label,
            "caption": clean_inline(m.group(3))[:400],
            "section": sec["id"] if sec else "",
        }
    return list(results.values())


def extract_algorithms(markdown: str, sections: list[dict]) -> list[dict]:
    """抽取算法框（Algorithm N 到下一章节/下一个算法之间）。"""
    results: list[dict] = []
    seen: set[str] = set()
    pattern = re.compile(r"(?:^|\n)[ \t]*Algorithm\s+(\d+)\s*[:.]?\s*([^\n]{0,160})")
    matches = list(pattern.finditer(markdown))
    for idx, m in enumerate(matches):
        num = m.group(1)
        if num in seen:
            continue
        seen.add(num)
        start = m.start()
        end = len(markdown)
        if idx + 1 < len(matches):
            end = min(end, matches[idx + 1].start())
        nxt = re.search(r"\n#{1,6}\s+", markdown[m.end():])
        if nxt:
            end = min(end, m.end() + nxt.start())
        end = min(end, start + 3500)
        body = markdown[start:end].strip()
        sec = _find_section(start, sections)
        results.append({
            "label": f"Algorithm {num}",
            "title": clean_inline(m.group(2))[:200],
            "section": sec["id"] if sec else "",
            "preview": excerpt(body, 600),
        })
    return results


def build_structure(markdown: str) -> dict:
    """抽取全部结构，返回 dict（sections 含完整 content）。"""
    sections = extract_sections(markdown)
    equations, unnumbered = extract_equations(markdown, sections)
    tables = extract_tables(markdown, sections)
    figures = extract_figures(markdown, sections)
    algorithms = extract_algorithms(markdown, sections)
    return {
        "sections": sections,
        "equations": equations,
        "unnumbered_equations": unnumbered,
        "tables": tables,
        "figures": figures,
        "algorithms": algorithms,
    }


def structure_summary(structure: dict) -> dict:
    """paper.json 中保存的轻量结构（不含章节正文；参考文献不计入可引用章节）。"""
    def strip_content(sec: dict) -> dict:
        return {k: v for k, v in sec.items() if k != "content"}

    all_sections = structure.get("sections", [])
    usable = [s for s in all_sections if s.get("kind") != "references"]
    references_chars = sum(s.get("chars", 0) for s in all_sections if s.get("kind") == "references")
    return {
        "sections": [strip_content(s) for s in usable],
        "references_chars": references_chars,
        "equations": structure.get("equations", []),
        "unnumbered_equations": structure.get("unnumbered_equations", 0),
        "tables": structure.get("tables", []),
        "figures": structure.get("figures", []),
        "algorithms": structure.get("algorithms", []),
    }


def _safe_id(sid: str) -> str:
    out = re.sub(r"[^A-Za-z0-9._-]+", "_", sid).strip("._-")
    return out or "section"


def write_structure_files(workdir: Path, structure: dict) -> dict:
    """把结构写入 workdir：sections/*.md、equations.md、tables.md、figures.md、algorithms.md。"""
    workdir = Path(workdir)
    sections_dir = workdir / "sections"
    sections_dir.mkdir(parents=True, exist_ok=True)
    # 清理旧的章节文件，避免重复运行时残留
    for old in sections_dir.glob("*.md"):
        old.unlink()

    section_files: list[dict] = []
    idx = 0
    for sec in structure["sections"]:
        if sec.get("kind") == "references":
            continue  # 参考文献不写入章节文件（paper.md 保留全文）
        idx += 1
        name = f"{idx:02d}_{_safe_id(sec['id'])}.md"
        heading = sec["heading"]
        body = sec.get("content", "")
        write_text(sections_dir / name, f"# {heading}\n\n{body.strip()}\n")
        section_files.append({
            "id": sec["id"],
            "title": sec["title"],
            "kind": sec["kind"],
            "file": f"sections/{name}",
            "chars": sec["chars"],
        })
    write_json(sections_dir / "index.json", section_files)

    # 公式
    eq_lines = ["# 编号公式清单", ""]
    for eq in structure["equations"]:
        eq_lines.append(f"## Eq. ({eq['number']})  ·  §{eq['section'] or '?'}")
        eq_lines.append("")
        eq_lines.append(f"$$ {eq['latex']} $$")
        eq_lines.append("")
    if not structure["equations"]:
        eq_lines.append("（未抽取到编号公式；可能为无编号公式或 PDF 文本抽取受限，请以 paper.md 为准。）")
    write_text(workdir / "equations.md", "\n".join(eq_lines) + "\n")

    # 表格
    tb_lines = ["# 表格清单", ""]
    for tb in structure["tables"]:
        tb_lines.append(f"- **{tb['label']}**（§{tb['section'] or '?'}）：{tb['caption']}")
    if not structure["tables"]:
        tb_lines.append("（未抽取到表格标题。）")
    write_text(workdir / "tables.md", "\n".join(tb_lines) + "\n")

    # 图
    fg_lines = ["# 图清单", ""]
    for fg in structure["figures"]:
        fg_lines.append(f"- **{fg['label']}**（§{fg['section'] or '?'}）：{fg['caption']}")
    if not structure["figures"]:
        fg_lines.append("（未抽取到图标题。）")
    write_text(workdir / "figures.md", "\n".join(fg_lines) + "\n")

    # 算法
    al_lines = ["# 算法框清单", ""]
    for al in structure["algorithms"]:
        al_lines.append(f"## {al['label']}（§{al['section'] or '?'}）{('：' + al['title']) if al['title'] else ''}")
        al_lines.append("")
        al_lines.append("```text")
        al_lines.append(al["preview"])
        al_lines.append("```")
        al_lines.append("")
    if not structure["algorithms"]:
        al_lines.append("（未抽取到算法框。）")
    write_text(workdir / "algorithms.md", "\n".join(al_lines) + "\n")

    return {"section_files": section_files}
