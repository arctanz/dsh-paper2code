"""公共工具：JSON 读写、文本归一化、引文核验、章节引用匹配、slug 生成。"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any, Iterable

# 歧义审计的合法状态与类别
STATUSES = ("SPECIFIED", "PARTIALLY_SPECIFIED", "UNSPECIFIED")
CATEGORIES = ("architecture", "training", "data", "evaluation")
ALL_CATEGORIES = CATEGORIES + ("other",)

# 连字与特殊空白（PDF 抽取常见）
_LIGATURES = {
    "\ufb00": "ff",
    "\ufb01": "fi",
    "\ufb02": "fl",
    "\ufb03": "ffi",
    "\ufb04": "ffl",
    "\ufb05": "st",
    "\ufb06": "st",
    "\u00ad": "",  # soft hyphen
}


class Paper2CodeError(Exception):
    """可预期的业务错误：CLI 会把它转成 {"ok": false, "error": ...}。"""

    def __init__(self, message: str, code: str = "error", details: Any = None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.details = details


# ---------------------------------------------------------------------------
# JSON 读写
# ---------------------------------------------------------------------------

def read_json(path: str | Path, default: Any = None) -> Any:
    """读取 JSON 文件；不存在或解析失败时返回 default。"""
    p = Path(path)
    if not p.is_file():
        return default
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def write_json(path: str | Path, obj: Any) -> Path:
    """以 UTF-8 写出带缩进的 JSON（保留中文），返回写入路径。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return p


def write_text(path: str | Path, text: str) -> Path:
    """以 UTF-8 写出文本，返回写入路径。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def read_text(path: str | Path) -> str:
    """以 UTF-8 读取文本（无法解码的字节用替换符代替）。"""
    return Path(path).read_text(encoding="utf-8", errors="replace")


# ---------------------------------------------------------------------------
# 文本归一化与 slug
# ---------------------------------------------------------------------------

def slugify(text: str, max_len: int = 48, max_words: int = 6) -> str:
    """把标题转成小写下划线 slug（仅保留 ASCII 字母数字）。"""
    text = unicodedata.normalize("NFKD", str(text or ""))
    words = re.findall(r"[A-Za-z0-9]+", text.lower())
    slug = "_".join(words[:max_words])[:max_len].strip("_")
    return slug or "paper"


def clean_inline(text: str) -> str:
    """压缩连续空白为单个空格，用于标题/引文展示。"""
    return re.sub(r"\s+", " ", str(text or "")).strip()


def normalize_quote(text: str) -> str:
    """引文精确匹配用归一化：NFKC、修复连字、去软连字符、压缩空白。"""
    s = unicodedata.normalize("NFKC", str(text or ""))
    for k, v in _LIGATURES.items():
        s = s.replace(k, v)
    return re.sub(r"\s+", " ", s).strip()


def normalize_loose(text: str) -> str:
    """引文宽松匹配用归一化：只保留小写 ASCII 字母数字与 CJK 字符。

    这样能吸收 PDF/HTML 抽取引入的换行断词、连字符、标点、Markdown 强调符与
    LaTeX 定界符差异（例如 "sub-\nlayer" 与 "sub-layer" 都归一为 "sublayer"）。
    """
    s = unicodedata.normalize("NFKC", str(text or "")).lower()
    for k, v in _LIGATURES.items():
        s = s.replace(k, v)
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", s)


def excerpt(text: str, limit: int = 120) -> str:
    """截取单行摘要，超长加省略号。"""
    s = clean_inline(text)
    return s if len(s) <= limit else s[: limit - 1].rstrip() + "…"


# ---------------------------------------------------------------------------
# 引文核验
# ---------------------------------------------------------------------------

class QuoteIndex:
    """针对论文全文与各章节的引文检索索引。

    - 精确匹配：NFKC + 压缩空白后，大小写不敏感的子串匹配
    - 宽松匹配：仅保留字母数字与 CJK 的子串匹配（吸收排版差异）
    - 同时定位引文落在哪些章节，用于核对 evidence.section 是否写对
    """

    MIN_LOOSE_LEN = 12  # 引文过短（如 "512"）没有核验意义

    def __init__(self, sections: list[dict], full_markdown: str):
        self.sections = sections or []
        self.full_exact = normalize_quote(full_markdown).casefold()
        self.full_loose = normalize_loose(full_markdown)
        self._sec_index: list[tuple[dict, str, str]] = []
        for sec in self.sections:
            content = sec.get("content", "") or ""
            if not content.strip():
                continue
            self._sec_index.append(
                (sec, normalize_quote(content).casefold(), normalize_loose(content))
            )

    def check(self, quote: str) -> dict:
        """核验一条引文，返回 {verified, method, sections, reason}。"""
        raw = str(quote or "").strip()
        if not raw:
            return {"verified": False, "method": None, "sections": [], "reason": "empty_quote"}
        q_exact = normalize_quote(raw).casefold()
        q_loose = normalize_loose(raw)
        if len(q_loose) < self.MIN_LOOSE_LEN:
            # 过短的引文不能作为可信依据（即使碰巧在原文中出现）
            return {
                "verified": False,
                "method": None,
                "sections": [],
                "reason": "quote_too_short",
            }

        exact_hits: list[str] = []
        loose_hits: list[str] = []
        for sec, sec_exact, sec_loose in self._sec_index:
            if q_exact in sec_exact:
                exact_hits.append(sec["id"])
            elif q_loose in sec_loose:
                loose_hits.append(sec["id"])

        if exact_hits:
            return {"verified": True, "method": "exact", "sections": exact_hits, "reason": "ok"}
        if loose_hits:
            return {"verified": True, "method": "loose", "sections": loose_hits, "reason": "ok"}
        if q_exact in self.full_exact:
            return {"verified": True, "method": "exact", "sections": [], "reason": "ok_outside_sections"}
        if q_loose in self.full_loose:
            return {"verified": True, "method": "loose", "sections": [], "reason": "ok_outside_sections"}
        return {"verified": False, "method": None, "sections": [], "reason": "quote_not_found"}


def normalize_section_ref(ref: str) -> str:
    """把 "§3.2" / "Sec. 3.2" / "Section 3.2" / "Appendix A" 归一为 "3.2" / "a"。"""
    s = normalize_quote(ref).lower().strip()
    s = s.replace("§", " ")
    s = re.sub(r"\b(?:section|sections|secs?\.?|appendix|chapter)\b", " ", s)
    s = s.replace("§", " ")
    s = re.sub(r"[\(\)\[\]]", " ", s)
    s = s.strip(" .,:;-")
    s = re.sub(r"\s+", " ", s)
    return s


def section_ref_matches(ref: str, sec: dict) -> bool:
    """判断引文标注的章节 ref 是否与引文实际所在章节 sec 一致。

    允许父子章节的宽松匹配（写 §3 而引文在 §3.1 视为可接受）。
    """
    r = normalize_section_ref(ref)
    if not r:
        return True
    sid = str(sec.get("id", "")).lower().strip()
    title = str(sec.get("title", "")).lower().strip()
    if not sid:
        return False
    if r == sid:
        return True
    if title and len(title) >= 4 and (r == title or r in title):
        return True
    if title and len(r) >= 4 and r in title:
        return True
    # 父子编号：3 与 3.1；A 与 A.1
    if sid.startswith(r + ".") or r.startswith(sid + "."):
        return True
    return False


def match_sections(ref: str, found_ids: Iterable[str], sections: list[dict]) -> bool:
    """在 found_ids 中查找与 ref 匹配的章节；引文未定位到章节时返回 True（无法判定）。"""
    ids = list(found_ids or [])
    if not ids or not normalize_section_ref(ref):
        return True
    by_id = {str(s.get("id", "")).lower(): s for s in sections}
    for fid in ids:
        sec = by_id.get(str(fid).lower())
        if sec is None:
            continue
        if section_ref_matches(ref, sec):
            return True
    return False


# ---------------------------------------------------------------------------
# 其他
# ---------------------------------------------------------------------------

def is_number_token(value: Any) -> bool:
    """判断是否为数字或数字字符串（用于公式/表格编号）。"""
    if isinstance(value, (int, float)):
        return True
    return bool(re.fullmatch(r"[0-9]+[a-z]?", str(value or "").strip().lower()))


def safe_int(value: Any, default: int, low: int | None = None, high: int | None = None) -> int:
    """把任意输入转成受范围约束的整数。"""
    try:
        out = int(float(value))
    except (TypeError, ValueError):
        out = default
    if low is not None:
        out = max(low, out)
    if high is not None:
        out = min(high, out)
    return out


def safe_float(value: Any, default: float, low: float | None = None, high: float | None = None) -> float:
    """把任意输入转成受范围约束的浮点数。"""
    try:
        out = float(value)
    except (TypeError, ValueError):
        out = default
    if low is not None:
        out = max(low, out)
    if high is not None:
        out = min(high, out)
    return out
