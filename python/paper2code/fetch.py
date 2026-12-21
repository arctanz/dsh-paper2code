"""论文抓取与解析：arXiv（HTML / LaTeX 源码 / PDF）与本地文件（PDF / TeX / Markdown）。

输出（写入 workdir）：
  paper.md            归一化后的论文全文（Markdown 风格，保留章节标题与编号公式）
  paper.json          元数据、抽取方式、结构摘要、官方代码链接
  sections/*.md       按章节拆分的正文
  equations.md        编号公式清单
  tables.md / figures.md / algorithms.md
"""

from __future__ import annotations

import gzip
import io
import re
import tarfile
import time
import unicodedata
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

from paper2code.common import (
    Paper2CodeError,
    clean_inline,
    excerpt,
    slugify,
    write_json,
    write_text,
)
from paper2code.structure import build_structure, structure_summary, write_structure_files

USER_AGENT = "dsh-paper2code/0.1 (academic paper reproduction tool)"
ATOM_NS = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}

METHOD_LABELS = {
    "arxiv-html": "arXiv 官方 HTML",
    "ar5iv-html": "ar5iv HTML",
    "latex-source": "arXiv LaTeX 源码",
    "pdf-pypdf": "PDF 文本（pypdf）",
    "local-pdf": "本地 PDF 文本（pypdf）",
    "local-tex": "本地 LaTeX 源码",
    "local-markdown": "本地 Markdown/文本",
    "local-html": "本地 HTML",
}


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

def http_get(url: str, timeout: int = 45, retries: int = 2) -> tuple[bytes, str]:
    """带重试的 GET，返回 (bytes, content_type)。4xx 不重试。"""
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read(), resp.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            last_err = e
            if 400 <= e.code < 500:
                raise Paper2CodeError(f"HTTP {e.code}: {url}", "http_error", {"status": e.code, "url": url})
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
        except Exception as e:  # URLError / timeout / 连接重置
            last_err = e
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
    raise Paper2CodeError(f"网络请求失败: {url} ({last_err})", "network_error", {"url": url})


def http_get_text(url: str, timeout: int = 45, retries: int = 1) -> str:
    data, _ = http_get(url, timeout=timeout, retries=retries)
    return _decode_text(data)


def _decode_text(data: bytes) -> str:
    for enc in ("utf-8", "utf-16", "gb18030", "latin-1"):
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace")


# ---------------------------------------------------------------------------
# 输入源解析
# ---------------------------------------------------------------------------

ARXIV_NEW_RE = re.compile(r"^\d{4}\.\d{4,5}(v\d+)?$")
ARXIV_OLD_RE = re.compile(r"^[a-z-]+(?:\.[A-Z]{2})?/\d{7}(v\d+)?$")


def parse_source(source: str) -> dict:
    """识别输入类型：{"kind": "arxiv"|"local"|"url", ...}。"""
    raw = str(source or "").strip().strip('"').strip("'")
    if not raw:
        raise Paper2CodeError("source 不能为空：请提供 arXiv 编号/链接，或本地 PDF/TeX/Markdown 路径。", "invalid_source")

    if raw.startswith("http://") or raw.startswith("https://"):
        m = re.search(r"arxiv\.org/(?:abs|pdf|html|e-print)/([^\s?#]+)", raw)
        if m:
            aid = m.group(1)
            if aid.endswith(".pdf"):
                aid = aid[:-4]
            aid = aid.rstrip("/")
            if ARXIV_NEW_RE.match(aid) or ARXIV_OLD_RE.match(aid):
                return {"kind": "arxiv", "arxiv_id": aid, "input": raw}
        return {"kind": "url", "url": raw, "input": raw}

    if ARXIV_NEW_RE.match(raw) or ARXIV_OLD_RE.match(raw):
        return {"kind": "arxiv", "arxiv_id": raw, "input": raw}

    p = Path(raw).expanduser()
    if not p.is_absolute():
        p = (Path.cwd() / p).resolve()
    if not p.exists():
        raise Paper2CodeError(
            f"无法识别输入：既不是合法的 arXiv 编号/链接，也找不到本地文件：{raw}",
            "invalid_source",
        )
    return {"kind": "local", "path": str(p), "input": raw}


# ---------------------------------------------------------------------------
# arXiv 元数据
# ---------------------------------------------------------------------------

def fetch_arxiv_metadata(arxiv_id: str, timeout: int = 30) -> dict:
    """通过 arXiv API 获取元数据；失败时返回最小可用结构（不抛错）。"""
    base_id = re.sub(r"v\d+$", "", arxiv_id)
    url = f"https://export.arxiv.org/api/query?id_list={base_id}"
    meta = {
        "arxiv_id": arxiv_id,
        "base_id": base_id,
        "title": "",
        "authors": [],
        "abstract": "",
        "published": "",
        "updated": "",
        "categories": [],
        "primary_category": "",
        "comment": "",
        "journal_ref": "",
        "doi": "",
        "metadata_ok": False,
        "metadata_error": "",
    }
    try:
        xml_text = http_get_text(url, timeout=timeout, retries=1)
        root = ET.fromstring(xml_text)
        entry = root.find("a:entry", ATOM_NS)
        if entry is None:
            raise ValueError("arXiv API 响应缺少 <entry>")
        meta["title"] = clean_inline(entry.findtext("a:title", default="", namespaces=ATOM_NS))
        meta["abstract"] = clean_inline(entry.findtext("a:summary", default="", namespaces=ATOM_NS))
        meta["authors"] = [
            clean_inline(a.findtext("a:name", default="", namespaces=ATOM_NS))
            for a in entry.findall("a:author", ATOM_NS)
            if a.findtext("a:name", default="", namespaces=ATOM_NS)
        ]
        meta["published"] = clean_inline(entry.findtext("a:published", default="", namespaces=ATOM_NS))
        meta["updated"] = clean_inline(entry.findtext("a:updated", default="", namespaces=ATOM_NS))
        meta["categories"] = [c.get("term", "") for c in entry.findall("a:category", ATOM_NS) if c.get("term")]
        prim = entry.find("arxiv:primary_category", ATOM_NS)
        meta["primary_category"] = prim.get("term", "") if prim is not None else ""
        meta["comment"] = clean_inline(entry.findtext("arxiv:comment", default="", namespaces=ATOM_NS))
        meta["journal_ref"] = clean_inline(entry.findtext("arxiv:journal_ref", default="", namespaces=ATOM_NS))
        meta["doi"] = clean_inline(entry.findtext("arxiv:doi", default="", namespaces=ATOM_NS))
        meta["metadata_ok"] = bool(meta["title"])
        if not meta["metadata_ok"]:
            meta["metadata_error"] = "arXiv API 未返回标题（可能编号不存在）"
    except Exception as e:  # 元数据失败不阻断正文抓取
        meta["metadata_error"] = str(e)[:200]
    return meta


# ---------------------------------------------------------------------------
# HTML -> Markdown（针对 LaTeXML：arXiv 官方 HTML / ar5iv）
# ---------------------------------------------------------------------------

_SKIP_TAGS = {"script", "style", "noscript", "svg", "head", "nav", "footer", "template"}
_SKIP_CLASS_HINTS = ("ltx_page_header", "ltx_page_footer", "ltx_page_logo", "ltx_TOC")
_HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_BLOCK_TAGS = {
    "p", "div", "section", "article", "figure", "figcaption", "blockquote",
    "header", "main", "aside", "dl", "dd", "dt",
}


class _LatexmlHTMLToMarkdown(HTMLParser):
    """把 LaTeXML 生成的论文 HTML 转为保留标题 / 数学 / 表格的 Markdown 文本。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._suppress_tag: str | None = None
        self._suppress_depth = 0
        self._in_math = False
        self._eq_table_depth = 0
        self._table_depth = 0
        self._rows_in_table = 0
        self._cells_in_row = 0
        self._row_open = False
        self._heading: tuple[str, str] | None = None
        self._heading_buf: list[str] = []
        self._bold_runin = False
        self._in_listing_line = False

    # -- 输出辅助 --
    def _emit(self, s: str) -> None:
        if s:
            self.parts.append(s)

    def _emit_heading(self, tag: str, cls: str, text: str) -> None:
        if not text:
            return
        level = int(tag[1])
        if "ltx_title_document" in cls or level == 1:
            self._emit(f"\n\n# {text}\n\n")
        elif "ltx_title_abstract" in cls or (text.lower() == "abstract" and level >= 5):
            self._emit("\n\n## Abstract\n\n")
        elif "ltx_title_bibliography" in cls:
            self._emit("\n\n## References\n\n")
        elif "ltx_title_appendix" in cls:
            self._emit(f"\n\n## {text}\n\n")
        elif level <= 2:
            self._emit(f"\n\n## {text}\n\n")
        elif level == 3:
            self._emit(f"\n\n### {text}\n\n")
        else:
            self._emit(f"\n\n#### {text}\n\n")

    # -- HTMLParser 回调 --
    def handle_starttag(self, tag: str, attrs) -> None:
        attrs_d = {k: (v or "") for k, v in attrs}
        cls = attrs_d.get("class", "")

        if self._suppress_tag is not None:
            if tag == self._suppress_tag:
                self._suppress_depth += 1
            return
        if tag in _SKIP_TAGS or any(h in cls for h in _SKIP_CLASS_HINTS):
            self._suppress_tag = tag
            self._suppress_depth = 1
            return

        # 数学公式：优先使用 MathML 的 alttext（原始 LaTeX）
        if tag == "math":
            alt = clean_inline(attrs_d.get("alttext", ""))
            if self._heading is not None:
                self._heading_buf.append(f" ${alt}$ " if alt else "")
            elif alt:
                display = attrs_d.get("display", "inline")
                if display == "block" or self._eq_table_depth > 0:
                    self._emit(f" $${alt}$$ ")
                else:
                    self._emit(f"${alt}$")
            self._in_math = True
            return
        if self._in_math:
            return

        if tag in _HEADING_TAGS:
            if "ltx_title_paragraph" in cls:
                self._emit("\n\n**")
                self._bold_runin = True
            else:
                self._heading = (tag, cls)
                self._heading_buf = []
            return

        # 代码清单行（LaTeXML 用 div.ltx_listingline 表示每一行代码）
        # 输出为 4 空格缩进的代码块，避免代码注释（如 "# comment"）被误判为 Markdown 标题
        if "ltx_listingline" in cls:
            self._in_listing_line = True
            self._emit("\n    ")
            return

        if tag == "p":
            self._emit("\n\n")
        elif tag == "br":
            self._emit("\n")
        elif tag in _BLOCK_TAGS:
            self._emit("\n\n")
        elif tag in ("ul", "ol"):
            self._emit("\n")
        elif tag == "li":
            self._emit("\n- ")
        elif tag == "pre":
            self._emit("\n\n```\n")
        elif tag == "table":
            if "ltx_equation" in cls:
                self._eq_table_depth += 1
            else:
                self._table_depth += 1
                self._rows_in_table = 0
            self._emit("\n\n")
        elif tag == "tr":
            if self._eq_table_depth > 0:
                self._emit("\n")
            elif self._table_depth > 0:
                self._cells_in_row = 0
                self._row_open = True
                self._emit("\n| ")
        elif tag in ("td", "th"):
            if self._eq_table_depth == 0 and self._table_depth > 0 and self._row_open:
                if self._cells_in_row > 0:
                    self._emit(" | ")
                self._cells_in_row += 1
        elif tag in ("sup", "sub"):
            pass

    def handle_endtag(self, tag: str) -> None:
        if self._suppress_tag is not None:
            if tag == self._suppress_tag:
                self._suppress_depth -= 1
                if self._suppress_depth <= 0:
                    self._suppress_tag = None
                    self._suppress_depth = 0
            return
        if tag == "math":
            self._in_math = False
            return
        if self._in_math:
            return

        if self._heading is not None and tag == self._heading[0]:
            text = clean_inline("".join(self._heading_buf))
            htag, cls = self._heading
            self._heading = None
            self._heading_buf = []
            self._emit_heading(htag, cls, text)
            return
        if tag in _HEADING_TAGS and self._bold_runin:
            self._emit("** ")
            self._bold_runin = False
            return
        if tag == "div" and self._in_listing_line:
            self._in_listing_line = False
            self._emit("\n")
            return

        if tag == "p":
            self._emit("\n\n")
        elif tag in _BLOCK_TAGS:
            self._emit("\n\n")
        elif tag in ("ul", "ol", "li"):
            self._emit("\n")
        elif tag == "pre":
            self._emit("\n```\n\n")
        elif tag == "table":
            if self._eq_table_depth > 0:
                self._eq_table_depth -= 1
            elif self._table_depth > 0:
                self._table_depth -= 1
            self._emit("\n\n")
        elif tag == "tr":
            if self._eq_table_depth > 0:
                self._emit("\n")
            elif self._table_depth > 0 and self._row_open:
                self._emit(" |")
                self._rows_in_table += 1
                if self._rows_in_table == 1:
                    self._emit("\n|" + "---|" * max(self._cells_in_row, 1))
                self._row_open = False

    def handle_data(self, data: str) -> None:
        if self._suppress_tag is not None or self._in_math:
            return
        if self._heading is not None:
            self._heading_buf.append(data)
            return
        if self._in_listing_line:
            data = data.replace("\n", " ")
            # 保留行首缩进：仅把制表符换成空格
            data = data.replace("\t", "    ")
        elif self._table_depth > 0 and self._row_open:
            data = re.sub(r"\s+", " ", data).replace("|", "\\|")
        elif self._eq_table_depth > 0:
            data = re.sub(r"\s+", " ", data)
        self._emit(data)

    def result(self) -> str:
        text = "".join(self.parts)
        text = text.replace("\xa0", " ").replace("\u200b", "")
        out_lines: list[str] = []
        for line in text.split("\n"):
            if line.startswith("    "):
                out_lines.append(line.rstrip())  # 代码清单行：保留缩进
            else:
                line = re.sub(r"[ \t]{2,}", " ", line.strip())
                out_lines.append(line)
        text = "\n".join(out_lines)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return text.strip() + "\n"


def _extract_article_html(html: str) -> str:
    """截取 LaTeXML 的 <article class="ltx_document"> 主体，去掉导航/页脚。"""
    m = re.search(r"<article[^>]*class=\"[^\"]*ltx_document[^\"]*\"[^>]*>", html)
    if m:
        start = m.start()
        end = html.rfind("</article>")
        if end > start:
            return html[start : end + len("</article>")]
    b = re.search(r"<body[^>]*>", html)
    if b:
        e = html.rfind("</body>")
        if e > b.start():
            return html[b.start() : e + len("</body>")]
    return html


def html_to_markdown(html: str) -> str:
    """把论文 HTML 转为 Markdown 风格文本。"""
    article = _extract_article_html(html)
    parser = _LatexmlHTMLToMarkdown()
    try:
        parser.feed(article)
        parser.close()
    except Exception:
        pass
    return parser.result()


# ---------------------------------------------------------------------------
# LaTeX 源码 -> Markdown
# ---------------------------------------------------------------------------

_MATH_ENV_RE = re.compile(
    r"\\begin\{(equation|align|gather|multline|eqnarray|flalign|alignat|displaymath|math)(\*?)\}(.*?)\\end\{\1\2\}",
    re.S,
)
_SECTION_RE = re.compile(r"\\(section|subsection|subsubsection|paragraph)(\*?)\s*(?:\[[^\]]*\])?\s*\{")
_TEX_FLOAT_RE = re.compile(r"\\begin\{(table|table\*|algorithm|algorithm\*|figure|figure\*)\}(.*?)\\end\{\1\}", re.S)
_MULTI_NUMBER_ENVS = {"align", "gather", "eqnarray", "flalign", "alignat"}


def _strip_tex_comments(src: str) -> str:
    """逐行去掉未转义的 % 注释。"""
    out: list[str] = []
    for line in src.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        cut = len(line)
        i = 0
        while i < len(line):
            if line[i] == "%" and (i == 0 or line[i - 1] != "\\"):
                cut = i
                break
            i += 1
        out.append(line[:cut])
    return "\n".join(out)


def _extract_braced(s: str, open_index: int) -> tuple[str, int]:
    """open_index 指向 '{'；返回 (括号内内容, 右括号之后的位置)，支持嵌套。"""
    depth = 0
    start = open_index + 1
    i = open_index
    while i < len(s):
        c = s[i]
        if c == "\\":
            i += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return s[start:i], i + 1
        i += 1
    return s[start:], len(s)


class _TokenStore:
    """Math 等受保护片段暂存为占位符，避免被后续文本清理破坏。"""

    def __init__(self) -> None:
        self.tokens: dict[str, str] = {}

    def put(self, text: str) -> str:
        key = f"\x00T{len(self.tokens)}\x00"
        self.tokens[key] = text
        return key

    def restore(self, text: str) -> str:
        for key, value in self.tokens.items():
            text = text.replace(key, value)
        return text


class _EqCounter:
    def __init__(self) -> None:
        self.n = 0

    def next(self) -> str:
        self.n += 1
        return str(self.n)


def _convert_math_env(name: str, star: str, body: str, counter: _EqCounter) -> str:
    """把单个公式环境转为 `$$ ... $$ (N)` 文本（编号为按顺序重建）。"""
    body = re.sub(r"\\label\{[^{}]*\}", "", body)
    tag_m = re.search(r"\\tag\{([^{}]+)\}", body)
    body = re.sub(r"\\tag\{[^{}]*\}", "", body)

    if name == "math":
        row = clean_inline(body)
        return f"${row}$" if row else ""

    if name in _MULTI_NUMBER_ENVS:
        rows_out: list[str] = []
        for raw_row in re.split(r"\\\\", body):
            unnumbered = bool(re.search(r"\\(nonumber|notag)\b", raw_row))
            row = re.sub(r"\\(nonumber|notag)\b", "", raw_row)
            row = clean_inline(row.replace("&", " "))
            if not row:
                continue
            if star or unnumbered:
                rows_out.append(f"$$ {row} $$")
            elif tag_m and len(re.split(r'\\\\', body)) == 1:
                rows_out.append(f"$$ {row} $$ ({tag_m.group(1)})")
            else:
                rows_out.append(f"$$ {row} $$ ({counter.next()})")
        return "\n\n" + "\n\n".join(rows_out) + "\n\n" if rows_out else ""

    row = clean_inline(body.replace("&", " "))
    if not row:
        return ""
    if star or name == "displaymath":
        return f"\n\n$$ {row} $$\n\n"
    num = tag_m.group(1) if tag_m else counter.next()
    return f"\n\n$$ {row} $$ ({num})\n\n"


def _protect_math(src: str, store: _TokenStore) -> str:
    """把公式环境与行内/行间数学替换成占位符（编号在此阶段重建）。"""
    counter = _EqCounter()

    def env_repl(m: re.Match) -> str:
        rendered = _convert_math_env(m.group(1), m.group(2), m.group(3), counter)
        return store.put(rendered) if rendered else ""

    src = _MATH_ENV_RE.sub(env_repl, src)

    # \[ ... \] 与 $$ ... $$（无编号）
    src = re.sub(
        r"\\\[(.+?)\\\]",
        lambda m: store.put(f"\n\n$$ {clean_inline(m.group(1))} $$\n\n"),
        src,
        flags=re.S,
    )
    src = re.sub(
        r"\$\$(.+?)\$\$",
        lambda m: store.put(f"\n\n$$ {clean_inline(m.group(1))} $$\n\n"),
        src,
        flags=re.S,
    )
    # \( ... \) 与 $ ... $（行内，不跨空行）
    src = re.sub(
        r"\\\((.+?)\\\)",
        lambda m: store.put(f"${clean_inline(m.group(1))}$"),
        src,
        flags=re.S,
    )
    src = re.sub(
        r"(?<!\\)\$(?!\$)([^$\n]{1,400}?)(?<!\\)\$",
        lambda m: store.put(f"${clean_inline(m.group(1))}$"),
        src,
    )
    return src


def _convert_sections(doc: str, appendix_pos: int | None) -> str:
    """把 \\section 等命令转为 Markdown 标题，并重建章节编号。"""
    counters = [0, 0, 0]
    app_counters = [0, 0, 0]
    out: list[str] = []
    last = 0
    for m in _SECTION_RE.finditer(doc):
        if m.start() < last:
            continue
        title, end = _extract_braced(doc, m.end() - 1)
        title = clean_inline(re.sub(r"\\[a-zA-Z]+\*?", "", title)).replace("{", "").replace("}", "")
        name, star = m.group(1), m.group(2) == "*"
        out.append(doc[last:m.start()])
        last = end
        if name == "paragraph":
            out.append(f"\n\n** {title} ** ")
            continue
        level = {"section": 0, "subsection": 1, "subsubsection": 2}[name]
        hashes = "#" * (2 + level)
        if star:
            out.append(f"\n\n{hashes} {title}\n\n")
            continue
        in_app = appendix_pos is not None and m.start() >= appendix_pos
        cnt = app_counters if in_app else counters
        cnt[level] += 1
        for d in range(level + 1, 3):
            cnt[d] = 0
        if in_app:
            letter = chr(ord("A") + cnt[0] - 1)
            sid = letter if level == 0 else letter + "." + ".".join(str(cnt[d]) for d in range(1, level + 1))
        else:
            sid = ".".join(str(cnt[d]) for d in range(0, level + 1))
        out.append(f"\n\n{hashes} {sid} {title}\n\n")
    out.append(doc[last:])
    return "".join(out)


def _tex_plain(text: str) -> str:
    """粗略去掉算法/表格体中的 LaTeX 命令，保留可读文本。"""
    s = re.sub(r"\\label\{[^{}]*\}", "", text)
    s = re.sub(r"\\(?:begin|end)\{[^{}]*\}", "", s)
    s = re.sub(r"\\(?:hline|toprule|midrule|bottomrule|centering|small|footnotesize|normalsize|noindent)\b", " ", s)
    s = re.sub(r"\\[a-zA-Z]+\*?", "", s)
    s = s.replace("{", " ").replace("}", " ").replace("&", " ")
    s = s.replace("\\\\", "\n")
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def _tex_tabular_to_md(body: str) -> str:
    """把 tabular 环境转为 Markdown 管道表（尽力而为）。"""
    m = re.search(r"\\begin\{tabular\}\s*\{", body)
    if not m:
        return ""
    _, spec_end = _extract_braced(body, m.end() - 1)
    end = body.find("\\end{tabular}", spec_end)
    inner = body[spec_end : end if end >= 0 else len(body)]
    inner = re.sub(r"\\(?:hline|toprule|midrule|bottomrule|centering|small|footnotesize|normalsize)\b", " ", inner)
    inner = re.sub(r"\\(?:cmidrule|cline)(?:\([^)]*\))?\{[^{}]*\}", " ", inner)
    rows: list[list[str]] = []
    for raw_row in re.split(r"\\\\", inner):
        raw_row = raw_row.strip()
        if not raw_row:
            continue
        cells = [clean_inline(c) for c in raw_row.split("&")]
        if any(cells):
            rows.append(cells)
    if not rows:
        return ""
    ncols = max(len(r) for r in rows)
    lines = []
    for idx, cells in enumerate(rows):
        cells = cells + [""] * (ncols - len(cells))
        lines.append("| " + " | ".join(cells) + " |")
        if idx == 0:
            lines.append("|" + "---|" * ncols)
    return "\n".join(lines)


def _convert_floats(doc: str) -> str:
    """把 table / algorithm / figure 浮动体转为可读文本。"""
    table_no = 0
    algo_no = 0
    fig_no = 0

    def repl(m: re.Match) -> str:
        nonlocal table_no, algo_no, fig_no
        env = m.group(1).rstrip("*")
        body = m.group(2)
        caption = ""
        cap_m = re.search(r"\\caption\s*(?:\[[^\]]*\])?\s*\{", body)
        if cap_m:
            cap, cap_end = _extract_braced(body, cap_m.end() - 1)
            caption = clean_inline(re.sub(r"\\label\{[^{}]*\}", "", cap))
            caption = re.sub(r"\\[a-zA-Z]+\*?", "", caption).replace("{", "").replace("}", "")
            body = body[: cap_m.start()] + body[cap_end:]
        body = re.sub(r"\\label\{[^{}]*\}", "", body)

        if env == "table":
            table_no += 1
            head = f"Table {table_no}: {caption}" if caption else f"Table {table_no}"
            tab = _tex_tabular_to_md(body)
            plain = _tex_plain(body)
            return f"\n\n{head}\n\n{tab or plain}\n\n"
        if env == "algorithm":
            algo_no += 1
            head = f"Algorithm {algo_no}: {caption}" if caption else f"Algorithm {algo_no}"
            return f"\n\n{head}\n\n{_tex_plain(body)}\n\n"
        fig_no += 1
        head = f"Figure {fig_no}: {caption}" if caption else f"Figure {fig_no}"
        return f"\n\n{head}\n\n"

    return _TEX_FLOAT_RE.sub(repl, doc)


def _cleanup_tex_text(doc: str) -> str:
    """清理正文中的 LaTeX 命令（引用、标签、字体命令、转义字符等）。"""
    doc = re.sub(r"\\[a-zA-Z]*cite[a-zA-Z]*\*?(?:\[[^\]]*\]){0,2}\{[^{}]*\}", "[cite]", doc)
    doc = re.sub(r"\\eqref\{([^{}]*)\}", r"(eq:\1)", doc)
    doc = re.sub(r"\\(?:ref|autoref|cref|Cref)\{([^{}]*)\}", r"(\1)", doc)
    doc = re.sub(r"\\label\{[^{}]*\}", "", doc)
    doc = re.sub(r"\\(?:vspace|hspace|vskip|hskip)\*?\{[^{}]*\}", " ", doc)
    doc = re.sub(r"\\(?:begin|end)\{[^{}]*\}", "\n", doc)
    doc = re.sub(r"\\item\b", "\n- ", doc)
    doc = re.sub(
        r"\\(?:maketitle|tableofcontents|newpage|clearpage|pagebreak|noindent|centering|"
        r"small|footnotesize|normalsize|large|Large|textbf|textit|emph|texttt|textrm|textsc|"
        r"text|mathrm|mathbf|mbox|thanks|and)\b",
        "",
        doc,
    )
    doc = doc.replace("~", " ")
    doc = doc.replace("\\&", "&").replace("\\%", "%").replace("\\_", "_").replace("\\#", "#").replace("\\$", "$")
    doc = re.sub(r"\\[,;:!]", " ", doc)
    doc = doc.replace("\\\\", "\n")
    doc = re.sub(r"\\[a-zA-Z]+\*?", "", doc)
    doc = doc.replace("{", "").replace("}", "")
    doc = re.sub(r"[ \t]+\n", "\n", doc)
    doc = re.sub(r"\n{3,}", "\n\n", doc)
    doc = re.sub(r"[ \t]{2,}", " ", doc)
    return doc


def tex_to_markdown(src: str) -> str:
    """把 LaTeX 论文源码转为 Markdown 风格文本（重建章节与公式编号）。"""
    src = _strip_tex_comments(src)
    begin = src.find("\\begin{document}")
    if begin >= 0:
        src = src[begin + len("\\begin{document}") :]
    end = src.find("\\end{document}")
    if end >= 0:
        src = src[:end]

    store = _TokenStore()
    doc = _protect_math(src, store)

    # 摘要
    doc = re.sub(r"\\begin\{abstract\}", "\n\n## Abstract\n\n", doc)
    doc = re.sub(r"\\end\{abstract\}", "\n\n", doc)

    # 浮动体（表格/算法/图）
    doc = _convert_floats(doc)

    # 附录位置（\appendix 之后编号改为 A、B、...）
    appendix_pos = doc.find("\\appendix")
    if appendix_pos >= 0:
        doc = doc.replace("\\appendix", " ")
    doc = _convert_sections(doc, appendix_pos if appendix_pos >= 0 else None)

    doc = _cleanup_tex_text(doc)
    doc = store.restore(doc)
    doc = re.sub(r"\n{3,}", "\n\n", doc)
    doc = re.sub(r"[ \t]+\n", "\n", doc)
    return doc.strip() + "\n"


def _decode_tex(data: bytes) -> str:
    for enc in ("utf-8", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _read_tex_bundle(raw: bytes) -> dict[str, str]:
    """从 arXiv e-print（tar.gz / 单文件 gzip / 原始 tex）中读取所有 .tex 文件。"""
    files: dict[str, str] = {}
    try:
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:*") as tf:
            for member in tf.getmembers():
                if not member.isfile() or not member.name.lower().endswith(".tex"):
                    continue
                if member.size > 5_000_000:
                    continue
                fh = tf.extractfile(member)
                if fh is None:
                    continue
                files[member.name] = _decode_tex(fh.read())
    except Exception:
        files = {}
    if files:
        return files

    try:
        data = gzip.decompress(raw)
    except Exception:
        data = raw
    if data[:200].count(b"\x00") > 10:
        return {}
    text = _decode_tex(data)
    if "\\documentclass" in text or "\\begin{document}" in text or len(text) > 500:
        files["main.tex"] = text
    return files


def _expand_inputs(main: str, files: dict[str, str]) -> str:
    """把主文件中的 \\input / \\include 替换为同包内对应文件内容（一层展开）。"""
    by_base = {Path(name).name: name for name in files}
    by_stem = {Path(name).stem: name for name in files}

    def repl(m: re.Match) -> str:
        ref = m.group(1).strip()
        cand = ref if ref.endswith(".tex") else ref + ".tex"
        name = by_base.get(cand) or by_stem.get(Path(ref).stem)
        if name and files.get(name) and len(files[name]) < 400_000:
            return files[name]
        return ""

    return re.sub(r"\\(?:input|include)\{([^{}]+)\}", repl, main)


def latex_source_to_markdown(raw: bytes) -> tuple[str | None, dict]:
    """解析 arXiv e-print 源码；失败时返回 (None, info)。"""
    info: dict = {"method": "latex-source", "tex_files": [], "reason": ""}
    files = _read_tex_bundle(raw)
    info["tex_files"] = sorted(files.keys())[:20]
    if not files:
        info["reason"] = "no_tex_files"
        return None, info

    candidates = [(name, text) for name, text in files.items() if "\\begin{document}" in text]
    if candidates:
        name, main = max(candidates, key=lambda kv: len(kv[1]))
    else:
        name, main = max(files.items(), key=lambda kv: len(kv[1]))
    info["tex_file"] = name
    main = _expand_inputs(main, files)
    info["source_chars"] = len(main)

    if "\\includepdf" in main and len(main) < 4000:
        info["reason"] = "pdf-only-eprint"
        return None, info

    md = tex_to_markdown(main)
    return md, info


# ---------------------------------------------------------------------------
# PDF -> Markdown（pypdf 兜底）
# ---------------------------------------------------------------------------

def _normalize_pdf_text(text: str) -> str:
    s = unicodedata.normalize("NFKC", text)
    ligatures = {"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl", "\ufb05": "st", "\ufb06": "st", "\u00ad": ""}
    for k, v in ligatures.items():
        s = s.replace(k, v)
    return s.replace("\xa0", " ")


def _looks_like_pdf_heading(line: str) -> bool:
    if not line or len(line) > 95:
        return False
    low = line.lower().strip(" .:")
    if low in ("abstract", "references", "acknowledgments", "acknowledgements"):
        return True
    if re.match(r"^Appendix(?:\s+[A-Z])?\b.{0,60}$", line) and len(line) <= 70:
        return True
    m = re.match(r"^(\d+(?:\.\d+)*)\.?\s+([A-Z][^\n]{1,80})$", line)
    if not m:
        return False
    if line.rstrip().endswith((".", ",", ";", ":")):
        return False
    if re.search(r"\b(?:Figure|Table|Fig\.|Eq\.|Equation|Algorithm)\b", line):
        return False
    if re.search(r"[=<>|]", line):
        return False
    words = line.split()
    if len(words) > 12:
        return False
    # 标题通常不含过多小写虚词连缀；限制为 1-2 行内短句
    return True


def _markdown_from_pdf_text(text: str) -> str:
    out: list[str] = []
    for raw in text.split("\n"):
        line = raw.strip()
        if not line:
            out.append("")
            continue
        if re.fullmatch(r"\d{1,3}", line):
            continue  # 页码
        if _looks_like_pdf_heading(line):
            out.append("")
            out.append("## " + clean_inline(line))
            out.append("")
        else:
            out.append(line)
    md = "\n".join(out)
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md.strip() + "\n"


def pdf_to_markdown(pdf_bytes: bytes, title: str = "") -> str:
    """用 pypdf 抽取 PDF 文本并粗略还原章节标题。"""
    try:
        from pypdf import PdfReader  # type: ignore
    except ImportError:
        try:
            from PyPDF2 import PdfReader  # type: ignore
        except ImportError:
            raise Paper2CodeError(
                "未安装 pypdf，无法解析 PDF。请运行 `pip install pypdf`，或改用 arXiv HTML 可用的论文。",
                "missing_pypdf",
            )
    reader = PdfReader(io.BytesIO(pdf_bytes))
    pages: list[str] = []
    for page in reader.pages:
        try:
            pages.append(page.extract_text() or "")
        except Exception:
            pages.append("")
    text = _normalize_pdf_text("\n\n".join(pages))
    md = _markdown_from_pdf_text(text)
    if title:
        md = f"# {clean_inline(title)}\n\n{md}"
    return md


# ---------------------------------------------------------------------------
# 文本质量检查
# ---------------------------------------------------------------------------

_STOP_TITLE_WORDS = {
    "with", "from", "that", "this", "using", "into", "over", "under", "between",
    "based", "towards", "toward", "for", "and", "the", "via", "without", "about",
    "through", "their", "your", "our", "are", "can", "not",
}
_COMMON_WORDS = ("the", "and", "of", "in", "to", "we", "is", "for", "that", "with", "this", "are", "as", "by", "on", "be", "from", "not", "or", "an")
_BAD_MARKERS = (
    "Experimental support, please view the build logs",
    "Conversion report",
    "We are continuing to improve HTML versions of papers",
)


def check_text_quality(md: str, title: str = "") -> tuple[bool, str]:
    """判断抽取文本是否像一篇正常论文，返回 (是否合格, 原因)。"""
    if not md or len(md) < 1500:
        return False, f"文本过短（{len(md or '')} 字符）"
    for marker in _BAD_MARKERS:
        if marker in md:
            return False, "HTML 转换失败页（arXiv 未生成正文）"

    plain = re.sub(r"[#*`>$$\[\]()]", " ", md)
    non_space = [c for c in plain if not c.isspace()]
    if not non_space:
        return False, "无有效文本"
    alpha = sum(1 for c in non_space if c.isalpha())
    ratio = alpha / len(non_space)
    if ratio < 0.5:
        return False, f"字母占比过低（{ratio:.0%}），可能是乱码"

    low = plain.lower()
    found = sum(1 for w in _COMMON_WORDS if re.search(rf"\b{w}\b", low))
    if found < 5:
        return False, "英文常用词过少，不像论文正文"

    if title:
        words = [w.lower() for w in re.findall(r"[A-Za-z]{4,}", title) if w.lower() not in _STOP_TITLE_WORDS]
        if len(words) >= 2:
            head = low[:8000]
            hit = sum(1 for w in set(words) if w in head)
            if hit / len(set(words)) < 0.5:
                return False, f"标题词命中率过低（{hit}/{len(set(words))}），可能不是目标论文"
    return True, "ok"


# ---------------------------------------------------------------------------
# 论文中提及的代码仓库（自动抽取的候选，不能单凭此断定官方性）
# ---------------------------------------------------------------------------

def _clean_repo_url(url: str) -> str:
    url = url.strip().rstrip(".,;:)]}'\"")
    url = re.sub(r"/tree/.*$", "", url)
    return url.rstrip("/")


def find_official_code(text: str, arxiv_id: str | None, timeout: int = 20) -> list[dict]:
    """从论文正文与 arXiv 摘要页中抽取代码仓库链接候选（需人工确认官方性）。"""
    found: list[dict] = []
    seen: set[str] = set()
    repo_re = re.compile(r"https?://(?:github\.com|gitlab\.com|bitbucket\.org)/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")

    def add(url: str, source: str, context: str) -> None:
        url = _clean_repo_url(url)
        if not re.match(r"^https?://(?:github\.com|gitlab\.com|bitbucket\.org)/[^/]+/[^/]+$", url):
            return
        if re.match(r"^https?://github\.com/(arxiv|deepseek-ai/deepseek-harness)\b", url, re.I):
            return
        key = url.lower()
        if key in seen:
            return
        seen.add(key)
        found.append({"url": url, "source": source, "context": excerpt(context, 200)})

    if text:
        for m in repo_re.finditer(text):
            start = max(0, m.start() - 100)
            end = min(len(text), m.end() + 100)
            add(m.group(0), "paper_text", text[start:end].replace("\n", " "))

    if arxiv_id:
        base_id = re.sub(r"v\d+$", "", arxiv_id)
        try:
            html = http_get_text(f"https://arxiv.org/abs/{base_id}", timeout=timeout, retries=0)
            for m in re.finditer(r'href="(https?://(?:github\.com|gitlab\.com|bitbucket\.org)/[^"]+)"', html):
                add(m.group(1), "arxiv_page", "arXiv abstract page link")
        except Exception:
            pass
    return found


# ---------------------------------------------------------------------------
# 抓取主流程
# ---------------------------------------------------------------------------

def _acquire_arxiv_text(arxiv_id: str, title: str, timeout: int) -> tuple[str, str, list[dict]]:
    """按 arXiv HTML → ar5iv → LaTeX 源码 → PDF 顺序尝试，返回 (markdown, method, attempts)。"""
    attempts: list[dict] = []
    base_id = re.sub(r"v\d+$", "", arxiv_id)

    # 1) HTML 源（官方优先，其次 ar5iv）
    for method, url in (
        ("arxiv-html", f"https://arxiv.org/html/{arxiv_id}"),
        ("ar5iv-html", f"https://ar5iv.labs.arxiv.org/html/{base_id}"),
    ):
        try:
            html = http_get_text(url, timeout=timeout, retries=1)
            md = html_to_markdown(html)
            ok, reason = check_text_quality(md, title)
            attempts.append({"method": method, "ok": ok, "reason": reason, "chars": len(md)})
            if ok:
                return md, method, attempts
        except Exception as e:
            attempts.append({"method": method, "ok": False, "reason": str(e)[:160], "chars": 0})

    # 2) LaTeX 源码
    try:
        raw, _ = http_get(f"https://arxiv.org/e-print/{arxiv_id}", timeout=timeout, retries=1)
        md, info = latex_source_to_markdown(raw)
        if md:
            ok, reason = check_text_quality(md, title)
            attempts.append({"method": "latex-source", "ok": ok, "reason": reason, "chars": len(md), "info": info})
            if ok:
                return md, "latex-source", attempts
        else:
            attempts.append({"method": "latex-source", "ok": False, "reason": info.get("reason") or "无正文", "chars": 0})
    except Exception as e:
        attempts.append({"method": "latex-source", "ok": False, "reason": str(e)[:160], "chars": 0})

    # 3) PDF（pypdf）
    try:
        pdf_bytes, _ = http_get(f"https://arxiv.org/pdf/{arxiv_id}", timeout=max(timeout, 60), retries=1)
        md = pdf_to_markdown(pdf_bytes, title)
        ok, reason = check_text_quality(md, title)
        attempts.append({"method": "pdf-pypdf", "ok": ok, "reason": reason, "chars": len(md)})
        if ok:
            return md, "pdf-pypdf", attempts
    except Exception as e:
        attempts.append({"method": "pdf-pypdf", "ok": False, "reason": str(e)[:160], "chars": 0})

    reasons = "; ".join(f"{a['method']}: {a['reason']}" for a in attempts)
    raise Paper2CodeError(
        f"无法从 arXiv 获取可用正文。尝试记录：{reasons}",
        "extraction_failed",
        {"attempts": attempts},
    )


def _load_local_text(path: Path, timeout: int) -> tuple[str, str, dict]:
    """读取本地文件并转为 Markdown，返回 (markdown, method, extra)。"""
    suffix = path.suffix.lower()
    extra: dict = {"local_path": str(path), "file_size": path.stat().st_size}
    if suffix == ".pdf":
        md = pdf_to_markdown(path.read_bytes(), path.stem)
        return md, "local-pdf", extra
    if suffix == ".tex":
        text = _decode_tex(path.read_bytes())
        text = _expand_inputs(text, {path.name: text})
        return tex_to_markdown(text), "local-tex", extra
    if suffix in (".md", ".markdown", ".txt"):
        text = path.read_text(encoding="utf-8", errors="replace")
        if suffix == ".txt":
            text = _markdown_from_pdf_text(_normalize_pdf_text(text))
        return text, "local-markdown", extra
    if suffix in (".html", ".htm"):
        return html_to_markdown(path.read_text(encoding="utf-8", errors="replace")), "local-html", extra
    raise Paper2CodeError(
        f"不支持的本地文件类型：{suffix or '(无扩展名)'}。支持 .pdf / .tex / .md / .txt / .html。",
        "unsupported_local_file",
    )


def fetch_paper(
    source: str,
    workdir: str | Path | None = None,
    slug: str | None = None,
    timeout: int = 45,
    offline: bool = False,
) -> dict:
    """抓取并解析论文，写入 workdir，返回摘要 dict。"""
    src = parse_source(source)
    extra: dict = {}
    official_code: list[dict] = []

    if src["kind"] == "url":
        if offline:
            raise Paper2CodeError("离线模式下不支持直接 URL 输入。", "offline")
        raw, ctype = http_get(src["url"], timeout=max(timeout, 60), retries=1)
        if "pdf" in ctype.lower() or raw[:4] == b"%PDF":
            body = pdf_to_markdown(raw, "")
            method = "pdf-pypdf"
        else:
            body = html_to_markdown(_decode_text(raw))
            method = "arxiv-html"
        metadata = {
            "arxiv_id": "",
            "base_id": "",
            "title": "",
            "authors": [],
            "abstract": "",
            "published": "",
            "updated": "",
            "categories": [],
            "primary_category": "",
            "comment": "",
            "journal_ref": "",
            "doi": "",
            "metadata_ok": False,
            "metadata_error": "",
        }
        source_type = "url"
        attempts = [{"method": method, "ok": True, "reason": "ok", "chars": len(body)}]
        abs_url = ""
        pdf_url = src["url"]
        arxiv_id = ""
        extra = {"url": src["url"]}
    elif src["kind"] == "arxiv":
        arxiv_id = src["arxiv_id"]
        base_id = re.sub(r"v\d+$", "", arxiv_id)
        abs_url = f"https://arxiv.org/abs/{arxiv_id}"
        pdf_url = f"https://arxiv.org/pdf/{arxiv_id}"
        if offline:
            raise Paper2CodeError("离线模式下不能抓取 arXiv 论文。", "offline")
        metadata = fetch_arxiv_metadata(arxiv_id, timeout=min(timeout, 30))
        metadata["base_id"] = base_id
        body, method, attempts = _acquire_arxiv_text(arxiv_id, metadata.get("title", ""), timeout)
        official_code = find_official_code(body, arxiv_id, timeout=min(timeout, 20))
        source_type = "arxiv"
    else:  # local
        path = Path(src["path"])
        body, method, extra = _load_local_text(path, timeout)
        arxiv_id = ""
        abs_url = ""
        pdf_url = ""
        title_guess = path.stem.replace("_", " ").replace("-", " ").strip()
        m = re.search(r"^#\s+(.+)$", body, re.M)
        if m:
            title_guess = clean_inline(m.group(1))
        metadata = {
            "arxiv_id": "",
            "base_id": "",
            "title": title_guess,
            "authors": [],
            "abstract": "",
            "published": "",
            "updated": "",
            "categories": [],
            "primary_category": "",
            "comment": "",
            "journal_ref": "",
            "doi": "",
            "metadata_ok": False,
            "metadata_error": "本地文件不含 arXiv 元数据",
        }
        attempts = [{"method": method, "ok": True, "reason": "ok", "chars": len(body)}]
        official_code = find_official_code(body, None, timeout=min(timeout, 15))
        source_type = "local"

    # 质量检查（本地文件也走一遍，避免把乱码/空文件写进工作目录）
    title = metadata.get("title") or (f"local:{Path(src.get('path', 'paper')).name}" if source_type == "local" else "")
    ok, reason = check_text_quality(body, title if source_type != "local" else "")
    if not ok and not (source_type == "local" and len(body) >= 300):
        raise Paper2CodeError(f"论文正文抽取质量不合格：{reason}", "extraction_failed", {"attempts": attempts})

    # 统一标题：本地文件无 # 标题时补上
    if source_type == "local" and not re.match(r"^\s*#\s+", body):
        body = f"# {title}\n\n{body}"

    final_slug = slugify(slug or title or (arxiv_id or "paper"))
    if workdir is None:
        wd = Path.cwd() / "paper2code_out" / final_slug
    else:
        wd = Path(workdir).expanduser()
        if not wd.is_absolute():
            wd = (Path.cwd() / wd).resolve()
    wd.mkdir(parents=True, exist_ok=True)

    # 组装 paper.md（头部元信息 + 正文）
    header_lines = [f"# {title}", ""]
    if arxiv_id:
        header_lines.append(f"- arXiv: {abs_url}")
    if metadata.get("authors"):
        authors = metadata["authors"]
        shown = ", ".join(authors[:12]) + (" 等" if len(authors) > 12 else "")
        header_lines.append(f"- Authors: {shown}")
    if metadata.get("published"):
        header_lines.append(f"- Published: {metadata['published'][:10]}")
    if metadata.get("categories"):
        header_lines.append(f"- Categories: {', '.join(metadata['categories'][:4])}")
    header_lines.append(f"- Extracted by: {method}")
    header = "\n".join(header_lines) + "\n\n---\n\n"
    paper_md = header + body.strip() + "\n"
    write_text(wd / "paper.md", paper_md)

    structure = build_structure(paper_md)
    write_structure_files(wd, structure)

    summary_struct = structure_summary(structure)
    extraction_label = METHOD_LABELS.get(method, method)
    paper_json = {
        "schema_version": 1,
        "slug": final_slug,
        "source_type": source_type,
        "arxiv_id": arxiv_id,
        "abs_url": abs_url,
        "pdf_url": pdf_url,
        "title": title,
        "authors": metadata.get("authors", []),
        "abstract": metadata.get("abstract", ""),
        "published": metadata.get("published", ""),
        "updated": metadata.get("updated", ""),
        "categories": metadata.get("categories", []),
        "primary_category": metadata.get("primary_category", ""),
        "comment": metadata.get("comment", ""),
        "journal_ref": metadata.get("journal_ref", ""),
        "doi": metadata.get("doi", ""),
        "metadata_ok": metadata.get("metadata_ok", False),
        "metadata_error": metadata.get("metadata_error", ""),
        "extraction": {
            "method": method,
            "label": extraction_label,
            "body_chars": len(body),
            "paper_md_chars": len(paper_md),
            "attempts": attempts,
            **extra,
        },
        "structure": summary_struct,
        "official_code": official_code,
        "workdir": str(wd.resolve()),
    }
    write_json(wd / "paper.json", paper_json)

    # 为后续步骤准备空目录
    (wd / "repo").mkdir(exist_ok=True)

    section_files = []
    idx = 0
    for sec in summary_struct["sections"]:
        if sec.get("kind") == "references":
            continue
        idx += 1
        section_files.append({
            "id": sec["id"],
            "title": sec["title"],
            "kind": sec["kind"],
            "chars": sec["chars"],
            "file": f"sections/{_section_filename(idx, sec['id'])}",
        })

    next_steps = [
        "阅读 paper.md 与 sections/*.md（方法、实验/实现细节、附录），公式见 equations.md，表格/图/算法见同名 md。",
        "写 contribution.md（核心贡献、实现范围、明确不实现的内容）。",
        "写 audit.json（逐项歧义审计，四类各至少 1 条，SPECIFIED/PARTIALLY_SPECIFIED 必须引用论文原句），然后调用 paper2code_audit_check。",
        "在 repo/ 下生成带引用锚点的实现代码，然后调用 paper2code_anchor_check。",
        "调用 paper2code_verify 运行最小可运行入口，修复直至通过。",
        "调用 paper2code_report 生成 REPORT.md。",
    ]

    return {
        "ok": True,
        "workdir": str(wd.resolve()),
        "repo_dir": str((wd / "repo").resolve()),
        "paper": {
            "slug": final_slug,
            "title": title,
            "authors": metadata.get("authors", [])[:8],
            "arxiv_id": arxiv_id,
            "abs_url": abs_url,
            "published": metadata.get("published", "")[:10],
            "categories": metadata.get("categories", [])[:4],
        },
        "extraction": {
            "method": method,
            "label": extraction_label,
            "body_chars": len(body),
            "sections": len(summary_struct["sections"]),
            "equations": len(summary_struct["equations"]),
            "tables": len(summary_struct["tables"]),
            "figures": len(summary_struct["figures"]),
            "algorithms": len(summary_struct["algorithms"]),
            "attempts": attempts,
        },
        "files": {
            "paper_md": "paper.md",
            "paper_json": "paper.json",
            "sections_index": "sections/index.json",
            "equations_md": "equations.md",
            "tables_md": "tables.md",
            "figures_md": "figures.md",
            "algorithms_md": "algorithms.md",
        },
        "section_ids": [{"id": s["id"], "title": s["title"], "kind": s["kind"], "chars": s["chars"]} for s in summary_struct["sections"]][:80],
        "official_code": official_code,
        "next_steps": next_steps,
    }


def _section_filename(idx: int, sid: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", sid).strip("._-") or "section"
    return f"{idx:02d}_{safe}.md"
