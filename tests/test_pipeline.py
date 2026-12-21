"""paper2code 流水线离线测试（仅用标准库 unittest，不访问网络）。

运行：python -m unittest discover -s tests -p "test_*.py" -v
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"
CLI = ROOT / "python" / "paper2code" / "cli.py"
sys.path.insert(0, str(ROOT / "python"))

from paper2code.anchors import run_anchor_check  # noqa: E402
from paper2code.audit import run_audit_check  # noqa: E402
from paper2code.common import (  # noqa: E402
    Paper2CodeError,
    QuoteIndex,
    match_sections,
    normalize_loose,
    normalize_quote,
    section_ref_matches,
)
from paper2code.fetch import (  # noqa: E402
    check_text_quality,
    fetch_paper,
    html_to_markdown,
    parse_source,
    tex_to_markdown,
)
from paper2code.report import generate_report  # noqa: E402
from paper2code.structure import build_structure, extract_sections  # noqa: E402
from paper2code.verify import run_verify  # noqa: E402

SMOKE_TEST_OK = '''"""最小可运行验证：TAO（CPU 玩具规模）。

# §2.1, Eq. 1 — 一阶矩 EMA 更新
# §2.1, Eq. 2 — 二阶矩 EMA 更新
# [UNSPECIFIED] batch size = 4（论文未指定）
# Table 1 — 默认超参数 alpha=0.001, beta1=0.9, beta2=0.999, epsilon=1e-8
"""

ALPHA = 0.001
BETA1 = 0.9
BETA2 = 0.999
EPS = 1e-8


def tao_step(x, grad, m, v, step):
    # §2.1, Eq. 1 — m_t = beta1 * m_{t-1} + (1 - beta1) * g_t
    m = [BETA1 * mi + (1 - BETA1) * gi for mi, gi in zip(m, grad)]
    # §2.1, Eq. 2 — v_t = beta2 * v_{t-1} + (1 - beta2) * g_t^2
    v = [BETA2 * vi + (1 - BETA2) * gi * gi for vi, gi in zip(v, grad)]
    # Algorithm 1 — 偏差校正后的参数更新（玩具实现省略偏差校正）
    x = [xi - ALPHA * mi / (vi ** 0.5 + EPS) for xi, mi, vi in zip(x, m, v)]
    return x, m, v


def main():
    x = [2.0, -3.0, 1.0, 4.0]  # [UNSPECIFIED] 玩具初始参数
    m = [0.0] * len(x)
    v = [0.0] * len(x)
    loss_before = sum(xi * xi for xi in x) / len(x)
    for step in range(1, 6):
        grad = [2.0 * xi for xi in x]  # 目标 f(x) = mean(x^2)，梯度 2x
        x, m, v = tao_step(x, grad, m, v, step)
    loss_after = sum(xi * xi for xi in x) / len(x)
    print(f"params: {len(x)}")
    print(f"loss before: {loss_before:.6f}")
    print(f"loss after 5 steps: {loss_after:.6f}")
    assert loss_after < loss_before, "TAO 应使玩具二次目标的损失下降"


if __name__ == "__main__":
    main()
'''

ANCHORED_MODEL = '''"""TAO 核心实现（测试用）。

# §2.1, Eq. 1 — 一阶矩更新
# §2.1, Eq. 2 — 二阶矩更新
# Table 1 — 默认超参数
# Algorithm 1 — 单步更新流程
# Appendix A — 不存在的章节不应出现在这里
"""
'''


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def valid_audit_items() -> list[dict]:
    """基于 tests/fixtures/mini_paper.md 的合法审计条目。"""
    return [
        {
            "id": "A1",
            "category": "architecture",
            "item": "moment update",
            "status": "SPECIFIED",
            "decision": "使用 beta1/beta2 的指数滑动平均维护一阶与二阶矩",
            "evidence": {
                "section": "2.1",
                "quote": "We compute the first moment as m_t = beta1 * m_{t-1} + (1 - beta1) * g_t.",
            },
            "assumption": "",
            "alternatives": [],
        },
        {
            "id": "T1",
            "category": "training",
            "item": "learning rate and epsilon",
            "status": "SPECIFIED",
            "decision": "alpha = 0.001, epsilon = 1e-8",
            "evidence": {
                "section": "2.1",
                "quote": "We use a default learning rate of alpha = 0.001 and epsilon = 1e-8 in all experiments.",
            },
            "assumption": "",
            "alternatives": [],
        },
        {
            "id": "T2",
            "category": "training",
            "item": "learning rate schedule",
            "status": "PARTIALLY_SPECIFIED",
            "decision": "使用恒定学习率 alpha = 0.001",
            "evidence": {
                "section": "2.1",
                "quote": "We use a default learning rate of alpha = 0.001 and epsilon = 1e-8 in all experiments.",
            },
            "assumption": "论文给出了默认学习率但未说明是否衰减，按恒定学习率实现",
            "alternatives": ["cosine decay"],
        },
        {
            "id": "D1",
            "category": "data",
            "item": "batch size",
            "status": "UNSPECIFIED",
            "decision": "smoke test 使用 batch_size = 4",
            "assumption": "论文未给出 batch size，取小值便于 CPU 运行",
            "alternatives": ["32", "64"],
        },
        {
            "id": "E1",
            "category": "evaluation",
            "item": "evaluation objective",
            "status": "SPECIFIED",
            "decision": "在合成二次目标上报告损失",
            "evidence": {
                "section": "3",
                "quote": "We evaluate on a synthetic quadratic objective and report the loss in Table 1.",
            },
            "assumption": "",
            "alternatives": [],
        },
    ]


class FetchAndStructureTests(unittest.TestCase):
    def test_parse_source_kinds(self):
        self.assertEqual(parse_source("1706.03762")["kind"], "arxiv")
        self.assertEqual(parse_source("https://arxiv.org/abs/2303.17651v2")["arxiv_id"], "2303.17651v2")
        self.assertEqual(parse_source("https://arxiv.org/pdf/1412.6980.pdf")["arxiv_id"], "1412.6980")
        self.assertEqual(parse_source(str(FIXTURES / "mini_paper.md"))["kind"], "local")
        with self.assertRaises(Paper2CodeError):
            parse_source("definitely-not-a-paper-or-id")
        with self.assertRaises(Paper2CodeError):
            parse_source("")

    def test_html_to_markdown_latexml(self):
        html = (FIXTURES / "mini_paper.html").read_text(encoding="utf-8")
        md = html_to_markdown(html)
        self.assertNotIn("navigation noise", md)
        self.assertNotIn("footer noise", md)
        self.assertIn("# Tiny HTML Paper", md)
        self.assertIn("## Abstract", md)
        self.assertIn("## 1 Introduction", md)
        self.assertIn("### 2.1 Update", md)
        self.assertIn("## Appendix A Extra", md)
        self.assertIn(r"$\mathbb{R}^d$", md)
        self.assertIn(r"$\beta = 0.9$", md)
        self.assertIn(r"$$x_{t+1} = x_t - \eta g_t$$ (1)", md)
        self.assertIn("| Name | Value |", md)
        self.assertIn("Table 1: Hyperparameters.", md)
        # 代码清单行必须保留缩进（不能被当成 Markdown 标题）
        self.assertIn("    # a comment line in code", md)
        lines = md.split("\n")
        self.assertFalse(any(line.startswith("# a comment") for line in lines))

    def test_tex_to_markdown(self):
        tex = (FIXTURES / "mini_paper.tex").read_text(encoding="utf-8")
        md = tex_to_markdown(tex)
        self.assertIn("## Abstract", md)
        self.assertIn("## 1 Introduction", md)
        self.assertIn("## 2 Method", md)
        self.assertIn("### 2.1 Details", md)
        self.assertIn("## A Extra Derivations", md)
        self.assertIn("### A.1 Proof Sketch", md)
        self.assertIn("$$ x_{t+1} = x_t - \\eta g_t $$ (1)", md)
        # align 环境：第 1 行编号 (2)，第 2 行 \nonumber 不编号，第 3 行编号 (3)
        self.assertIn("(2)", md)
        self.assertIn("(3)", md)
        self.assertNotIn("\\nonumber", md)
        self.assertIn("Table 1: Hyperparameters.", md)
        self.assertIn("| lr | 0.01 |", md)
        self.assertIn("Algorithm 1: Simple update", md)
        self.assertIn("$\\beta = 0.9$", md)
        self.assertNotIn("\\section", md)
        self.assertNotIn("\\cite", md)

        structure = build_structure(md)
        ids = [s["id"] for s in structure["sections"]]
        self.assertEqual(ids, ["abstract", "1", "2", "2.1", "A", "A.1"])
        eq_nums = [e["number"] for e in structure["equations"]]
        self.assertEqual(eq_nums[:3], ["1", "2", "3"])
        self.assertTrue(any(t["label"] == "Table 1" for t in structure["tables"]))
        self.assertTrue(any(a["label"] == "Algorithm 1" for a in structure["algorithms"]))

    def test_check_text_quality(self):
        ok, _ = check_text_quality("short", "Some Title")
        self.assertFalse(ok)
        ok, _ = check_text_quality(
            "Experimental support, please view the build logs for errors. " * 50,
            "Adam: A Method for Stochastic Optimization",
        )
        self.assertFalse(ok)
        md = (FIXTURES / "mini_paper.md").read_text(encoding="utf-8")
        # 本地 Markdown 去掉 arXiv 头部后正文较短，这里只验证不因标题不匹配而误杀
        ok, reason = check_text_quality(md, "")
        self.assertTrue(ok, reason)

    def test_fetch_local_markdown_and_structure(self):
        with tempfile.TemporaryDirectory() as tmp:
            wd = Path(tmp) / "wd"
            res = fetch_paper(str(FIXTURES / "mini_paper.md"), workdir=wd)
            self.assertTrue(res["ok"])
            self.assertEqual(res["paper"]["title"], "Tiny Adaptive Optimizer: A Toy Paper")
            self.assertEqual(res["extraction"]["method"], "local-markdown")
            self.assertTrue((wd / "paper.json").is_file())
            self.assertTrue((wd / "paper.md").is_file())
            self.assertTrue((wd / "repo").is_dir())
            self.assertTrue((wd / "sections" / "index.json").is_file())
            for name in ("equations.md", "tables.md", "figures.md", "algorithms.md"):
                self.assertTrue((wd / name).is_file(), name)

            paper = json.loads((wd / "paper.json").read_text(encoding="utf-8"))
            sec_ids = [s["id"] for s in paper["structure"]["sections"]]
            self.assertEqual(sec_ids, ["abstract", "1", "2", "2.1", "3", "4"])
            eq_nums = [e["number"] for e in paper["structure"]["equations"]]
            self.assertEqual(eq_nums, ["1", "2"])
            self.assertEqual(paper["structure"]["sections"][3]["title"], "Update Rule")
            self.assertTrue(any(t["label"] == "Table 1" for t in paper["structure"]["tables"]))
            self.assertTrue(any(f["label"] == "Figure 1" for f in paper["structure"]["figures"]))
            self.assertTrue(any(a["label"] == "Algorithm 1" for a in paper["structure"]["algorithms"]))
            code_urls = [c["url"] for c in paper["official_code"]]
            self.assertIn("https://github.com/example/tiny-adaptive-optimizer", code_urls)

            section_files = [f for f in res["section_ids"] if f["kind"] != "references"]
            self.assertEqual([f["id"] for f in section_files], ["abstract", "1", "2", "2.1", "3", "4"])
            self.assertTrue((wd / "sections" / "04_2.1.md").is_file())

    def test_fetch_offline_arxiv_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(Paper2CodeError) as ctx:
                fetch_paper("1706.03762", workdir=Path(tmp) / "wd", offline=True)
            self.assertEqual(ctx.exception.code, "offline")

    def test_fetch_local_html_and_tex(self):
        with tempfile.TemporaryDirectory() as tmp:
            r1 = fetch_paper(str(FIXTURES / "mini_paper.html"), workdir=Path(tmp) / "h")
            self.assertEqual(r1["extraction"]["method"], "local-html")
            self.assertIn("2.1", [s["id"] for s in r1["section_ids"]])
            r2 = fetch_paper(str(FIXTURES / "mini_paper.tex"), workdir=Path(tmp) / "t")
            self.assertEqual(r2["extraction"]["method"], "local-tex")
            ids = [s["id"] for s in r2["section_ids"]]
            self.assertIn("A", ids)
            self.assertIn("A.1", ids)


class QuoteAndAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.wd = Path(self.tmp.name) / "wd"
        fetch_paper(str(FIXTURES / "mini_paper.md"), workdir=self.wd)
        self.paper_md = (self.wd / "paper.md").read_text(encoding="utf-8")
        self.sections = extract_sections(self.paper_md)
        self.index = QuoteIndex(self.sections, self.paper_md)

    def tearDown(self):
        self.tmp.cleanup()

    def test_quote_index_matching(self):
        q = "We compute the first moment as m_t = beta1 * m_{t-1} + (1 - beta1) * g_t."
        r = self.index.check(q)
        self.assertTrue(r["verified"])
        self.assertEqual(r["method"], "exact")
        self.assertIn("2.1", r["sections"])

        # 大小写 / 多余空白 / 标点差异走宽松匹配
        r2 = self.index.check("we compute the first moment as m_t = beta1 * m_{t-1} + (1 - beta1) * g_t")
        self.assertTrue(r2["verified"])

        # 换行断词 + 连字符差异也能匹配
        self.assertEqual(normalize_loose("sub-\nlayer"), normalize_loose("sub-layer"))
        self.assertEqual(normalize_quote("a  b\nc"), "a b c")

        # 改写过的句子不能通过
        r3 = self.index.check("We calculate the first moment using an exponential average of gradients.")
        self.assertFalse(r3["verified"])
        self.assertEqual(r3["reason"], "quote_not_found")

        # 过短引文不通过
        r4 = self.index.check("g_t")
        self.assertFalse(r4["verified"])
        self.assertEqual(r4["reason"], "quote_too_short")

    def test_section_ref_matching(self):
        sec_21 = {"id": "2.1", "title": "Update Rule"}
        self.assertTrue(section_ref_matches("§2.1", sec_21))
        self.assertTrue(section_ref_matches("Sec. 2.1", sec_21))
        self.assertTrue(section_ref_matches("2", sec_21))  # 父章节
        self.assertFalse(section_ref_matches("3", sec_21))
        self.assertTrue(match_sections("2.1", ["2.1"], self.sections))
        self.assertFalse(match_sections("4", ["2.1"], self.sections))

    def test_audit_check_passes_with_valid_audit(self):
        (self.wd / "audit.json").write_text(
            json.dumps({"items": valid_audit_items()}, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        res = run_audit_check(self.wd)
        self.assertTrue(res["passed"], msg=json.dumps(res["errors"], ensure_ascii=False))
        self.assertEqual(res["summary"]["total"], 5)
        self.assertEqual(res["summary"]["verified_quotes"], 4)
        self.assertEqual(res["summary"]["missing_categories"], [])
        self.assertEqual(res["errors"], [])
        self.assertTrue((self.wd / "audit_check.json").is_file())
        by_id = {it["id"]: it for it in res["items"]}
        self.assertTrue(by_id["A1"]["quote_verified"])
        self.assertEqual(by_id["A1"]["quote_method"], "exact")
        self.assertTrue(by_id["A1"]["section_match"])
        self.assertEqual(by_id["T1"]["status"], "SPECIFIED")
        self.assertIsNone(by_id["D1"]["quote_verified"])

    def test_audit_check_detects_fabricated_quote_and_missing_category(self):
        items = valid_audit_items()
        items[0]["evidence"]["quote"] = "TAO is the best optimizer ever invented by humans."  # 编造的引文
        items[1]["evidence"]["section"] = "4"  # 引文实际在 §2.1
        items[4]["status"] = "UNSPECIFIED"
        items[4]["category"] = "other"  # 使 evaluation 类别缺失
        items[4].pop("evidence", None)
        items[4]["alternatives"] = ["other objective"]
        (self.wd / "audit.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
        res = run_audit_check(self.wd)
        self.assertFalse(res["passed"])
        codes = [e["code"] for e in res["errors"]]
        self.assertIn("unverified_quote", codes)
        self.assertIn("missing_category", codes)
        wcodes = [w["code"] for w in res["warnings"]]
        self.assertIn("section_mismatch", wcodes)
        by_id = {it["id"]: it for it in res["items"]}
        self.assertFalse(by_id["A1"]["quote_verified"])
        self.assertFalse(by_id["T1"]["section_match"])
        self.assertEqual(by_id["T1"]["found_in_sections"], ["2.1"])

    def test_audit_check_official_code_evidence_and_unspecified_warning(self):
        items = valid_audit_items()
        items[0]["evidence"] = {
            "source": "official_code",
            "url": "https://github.com/example/tiny-adaptive-optimizer/blob/main/tao.py#L10",
        }
        items[3].pop("alternatives", None)  # UNSPECIFIED 缺备选 → 仅告警
        (self.wd / "audit.json").write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
        res = run_audit_check(self.wd)
        self.assertTrue(res["passed"], msg=json.dumps(res["errors"], ensure_ascii=False))
        self.assertIn("no_alternatives", [w["code"] for w in res["warnings"]])
        by_id = {it["id"]: it for it in res["items"]}
        self.assertEqual(by_id["A1"]["evidence_source"], "official_code")

    def test_audit_check_errors_when_files_missing(self):
        with tempfile.TemporaryDirectory() as empty:
            with self.assertRaises(Paper2CodeError):
                run_audit_check(empty)
        with self.assertRaises(Paper2CodeError) as ctx:
            run_audit_check(self.wd)  # 尚无 audit.json
        self.assertEqual(ctx.exception.code, "missing_audit")


class AnchorCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.wd = Path(self.tmp.name) / "wd"
        fetch_paper(str(FIXTURES / "mini_paper.md"), workdir=self.wd)
        self.repo = self.wd / "repo"

    def tearDown(self):
        self.tmp.cleanup()

    def test_detects_unanchored_and_dangling(self):
        write(self.repo / "src" / "model.py", ANCHORED_MODEL + "\n# [UNSPECIFIED] eps 取 1e-8\n")
        write(self.repo / "configs" / "base.yaml", "# §2.1 — 默认超参数\n# [UNSPECIFIED] batch size\nlr: 0.001\n")
        write(self.repo / "src" / "plain.py", "def helper():\n    return 1\n")
        res = run_anchor_check(self.wd)
        self.assertFalse(res["passed"])
        self.assertIn("src/plain.py", res["unanchored_files"])
        self.assertEqual(res["summary"]["files_scanned"], 3)
        self.assertEqual(res["summary"]["files_with_anchors"], 2)
        self.assertAlmostEqual(res["summary"]["coverage"], 2 / 3, places=3)
        # ANCHORED_MODEL 中 "Appendix A" 引用了不存在的章节，应报悬空
        self.assertTrue(any(d["ref"].upper() == "A" for d in res["dangling_anchors"]))
        self.assertEqual(res["summary"]["tags"].get("UNSPECIFIED"), 2)
        self.assertTrue((self.wd / "anchors.json").is_file())

    def test_passes_when_all_files_anchored(self):
        write(self.repo / "src" / "model.py", ANCHORED_MODEL.replace("# Appendix A — 不存在的章节不应出现在这里\n", ""))
        write(self.repo / "configs" / "base.yaml", "# §2.1 — 默认超参数\nlr: 0.001\n")
        res = run_anchor_check(self.wd)
        self.assertTrue(res["passed"], msg=json.dumps(res, ensure_ascii=False)[:600])
        self.assertEqual(res["summary"]["coverage"], 1.0)
        self.assertEqual(res["summary"]["dangling_count"], 0)
        self.assertGreaterEqual(res["summary"]["total_anchors"], 6)

    def test_notebook_and_missing_repo(self):
        nb = {
            "cells": [
                {"cell_type": "code", "source": ["# §2.1, Eq. 1 — 一阶矩\n", "x = 1\n"]},
                {"cell_type": "markdown", "source": ["# 说明"]},
            ]
        }
        write(self.repo / "notebooks" / "walkthrough.ipynb", json.dumps(nb))
        res = run_anchor_check(self.wd)
        self.assertTrue(res["passed"], msg=json.dumps(res["summary"]))
        self.assertEqual(res["files"][0]["kind"], "notebook")
        with self.assertRaises(Paper2CodeError):
            run_anchor_check(self.wd, repo_dir=self.wd / "does-not-exist")


class VerifyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.wd = Path(self.tmp.name) / "wd"
        fetch_paper(str(FIXTURES / "mini_paper.md"), workdir=self.wd)
        self.repo = self.wd / "repo"

    def tearDown(self):
        self.tmp.cleanup()

    def test_verify_success_and_timeout_and_hints(self):
        write(self.repo / "smoke_test.py", SMOKE_TEST_OK)
        ok = run_verify(self.wd, "python smoke_test.py", timeout=60)
        self.assertTrue(ok["passed"])
        self.assertEqual(ok["exit_code"], 0)
        self.assertIn("loss after", ok["output_tail"])
        self.assertTrue((self.wd / "run.json").is_file())
        self.assertTrue((self.wd / "logs" / "verify.log").is_file())

        write(self.repo / "bad.py", "import definitely_missing_module_xyz\n")
        bad = run_verify(self.wd, "python bad.py", timeout=60)
        self.assertFalse(bad["passed"])
        self.assertTrue(any("definitely_missing_module_xyz" in h for h in bad["hints"]), bad["hints"])

        write(self.repo / "slow.py", "import time\ntime.sleep(30)\n")
        slow = run_verify(self.wd, "python slow.py", timeout=1)
        self.assertFalse(slow["passed"])
        self.assertTrue(slow["timed_out"])
        self.assertLess(slow["duration_sec"], 20)

        failed_setup = run_verify(self.wd, "python smoke_test.py", setup_command="python no_such_setup_script.py", timeout=30)
        self.assertFalse(failed_setup["passed"])
        self.assertTrue(failed_setup["skipped"])
        self.assertTrue((self.wd / "logs" / "setup.log").is_file())

    def test_verify_requires_repo_and_command(self):
        with self.assertRaises(Paper2CodeError):
            run_verify(self.wd, "   ")
        with self.assertRaises(Paper2CodeError):
            run_verify(Path(self.tmp.name) / "no-workdir", "python x.py")


class ReportEndToEndTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.wd = Path(self.tmp.name) / "wd"
        self.res = fetch_paper(str(FIXTURES / "mini_paper.md"), workdir=self.wd)
        self.repo = self.wd / "repo"

    def tearDown(self):
        self.tmp.cleanup()

    def _prepare_full(self):
        write(self.wd / "contribution.md", "# 核心贡献\n\n- 论文类型：训练方法\n- 贡献：提出 TAO 一阶优化器\n- 最小范围：一阶/二阶矩 EMA + 单步更新\n- 不实现：完整实验网格\n")
        write(self.wd / "audit.json", json.dumps({"items": valid_audit_items()}, ensure_ascii=False, indent=2))
        write(self.repo / "src" / "model.py", ANCHORED_MODEL.replace("# Appendix A — 不存在的章节不应出现在这里\n", ""))
        write(self.repo / "configs" / "base.yaml", "# §2.1 — 默认超参数\nlr: 0.001\n# [UNSPECIFIED] batch size\nbatch: 4\n")
        write(self.repo / "smoke_test.py", SMOKE_TEST_OK)
        write(self.repo / "README.md", "# TAO\n\n复现 Tiny Adaptive Optimizer。\n")
        write(
            self.wd / "checks.json",
            json.dumps(
                {
                    "items": [
                        {
                            "name": "损失下降",
                            "paper_value": "损失随迭代下降",
                            "paper_source": "§3, Figure 1",
                            "observed_value": "loss before 7.5 → after 5 steps 7.3",
                            "status": "match",
                            "note": "玩具二次目标",
                        }
                    ]
                },
                ensure_ascii=False,
            ),
        )

    def test_full_pipeline_and_determinism(self):
        self._prepare_full()
        self.assertTrue(run_audit_check(self.wd)["passed"])
        self.assertTrue(run_anchor_check(self.wd)["passed"])
        self.assertTrue(run_verify(self.wd, "python smoke_test.py", timeout=60)["passed"])
        rep = generate_report(self.wd)
        self.assertEqual(rep["overall_status"], "passed")
        self.assertTrue(rep["checks"]["audit"]["passed"])
        self.assertTrue(rep["checks"]["anchors"]["passed"])
        self.assertTrue(rep["checks"]["run"]["passed"])
        self.assertEqual(rep["checks"]["numeric_checks"]["match"], 1)
        self.assertTrue(Path(rep["report_path"]).is_file())
        self.assertTrue((self.wd / "report.json").is_file())

        md = (self.wd / "REPORT.md").read_text(encoding="utf-8")
        self.assertIn("# 复现报告：Tiny Adaptive Optimizer: A Toy Paper", md)
        self.assertIn("## 2. 实现决策溯源表", md)
        self.assertIn("✓ 已检出", md)
        self.assertIn("## 3. 未指定与部分指定项汇总", md)
        self.assertIn("batch_size = 4", md)
        self.assertIn("## 4. 引用锚定审计", md)
        self.assertIn("覆盖率：**100.0%**", md)
        self.assertIn("## 5. 运行与数值核对", md)
        self.assertIn("结果：**通过**", md)
        self.assertIn("一致 ✓", md)
        self.assertIn("**综合状态：通过", md)

        # 确定性：相同输入重复生成，REPORT.md 完全一致
        first = (self.wd / "REPORT.md").read_text(encoding="utf-8")
        generate_report(self.wd)
        second = (self.wd / "REPORT.md").read_text(encoding="utf-8")
        self.assertEqual(first, second)

    def test_report_flags_mismatch_and_missing_parts(self):
        self._prepare_full()
        run_audit_check(self.wd)
        run_anchor_check(self.wd)
        run_verify(self.wd, "python smoke_test.py", timeout=60)
        write(
            self.wd / "checks.json",
            json.dumps(
                {
                    "items": [
                        {
                            "name": "损失值",
                            "paper_value": "0.42",
                            "paper_source": "Table 1",
                            "observed_value": "0.55",
                            "status": "mismatch",
                            "note": "玩具规模不同",
                        }
                    ]
                },
                ensure_ascii=False,
            ),
        )
        rep = generate_report(self.wd)
        self.assertEqual(rep["overall_status"], "needs_attention")
        md = (self.wd / "REPORT.md").read_text(encoding="utf-8")
        self.assertIn("不一致 ✗", md)
        self.assertIn("**综合状态：需关注", md)

        # 全新目录：只有 paper.json 时也能生成报告，且状态为需关注
        with tempfile.TemporaryDirectory() as other:
            wd2 = Path(other) / "wd2"
            fetch_paper(str(FIXTURES / "mini_paper.md"), workdir=wd2)
            rep2 = generate_report(wd2)
            self.assertEqual(rep2["overall_status"], "needs_attention")
            md2 = (wd2 / "REPORT.md").read_text(encoding="utf-8")
            self.assertIn("尚未提供 `audit.json`", md2)
            self.assertIn("尚未执行运行验证", md2)

    def test_report_stale_audit_check_detected(self):
        self._prepare_full()
        run_audit_check(self.wd)
        # 修改 audit.json（更新时间晚于 audit_check.json）
        items = valid_audit_items()
        items[3]["decision"] = "batch_size = 8"
        write(self.wd / "audit.json", json.dumps({"items": items}, ensure_ascii=False))
        import os
        import time as _time

        future = _time.time() + 5
        os.utime(self.wd / "audit.json", (future, future))
        rep = generate_report(self.wd)
        self.assertTrue(rep["checks"]["audit"]["stale"])
        self.assertFalse(rep["checks"]["audit"]["passed"])
        md = (self.wd / "REPORT.md").read_text(encoding="utf-8")
        self.assertIn("核验结果可能已过期", md)


class CliTests(unittest.TestCase):
    def test_cli_always_prints_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = subprocess.run(
                [sys.executable, str(CLI), "audit-check", tmp],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            self.assertNotEqual(p.returncode, 0)
            data = json.loads(p.stdout)
            self.assertFalse(data["ok"])
            self.assertIn("error", data)

            p2 = subprocess.run(
                [sys.executable, str(CLI), "doctor"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            self.assertEqual(p2.returncode, 0, msg=p2.stderr)
            data2 = json.loads(p2.stdout)
            self.assertTrue(data2["ok"])
            self.assertIn("pypdf_available", data2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
