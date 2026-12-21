# 第三方来源与许可说明

本插件原创部分（插件入口、Python 流水线、技能编排与中文文档）采用 MIT 许可，见 [LICENSE](LICENSE)。

## 1. PrathamLearnsToCode/paper2code（MIT）

- 仓库：https://github.com/PrathamLearnsToCode/paper2code
- 许可：MIT License（Copyright (c) Pratham Grover）
- 复用了什么：
  - 工作流与防幻觉理念：歧义审计（SPECIFIED / PARTIALLY_SPECIFIED / UNSPECIFIED）、引用锚定（`§` 章节 / 公式 / 表格 / 附录）、`[UNSPECIFIED]` 标注、附录与脚注挖掘、官方代码仅作参考等。
  - 部分检查清单与写作规范经翻译、裁剪后改写为中文，放在 `skills/paper2code/references/` 中。
- 改写内容：
  - 原技能依赖 `pymupdf4llm / pdfplumber / requests / pyyaml`，本插件改为仅用 Python 标准库（可选 `pypdf` 兜底 PDF）的独立实现。
  - 新增确定性校验工具链：引文核验（`audit-check`）、引用锚定扫描（`anchor-check`）、带超时与日志的运行验证（`verify`）、中文复现报告生成（`report`）。
  - 原 `scripts/fetch_paper.py`、`scripts/extract_structure.py` 的逻辑被重写为支持 arXiv HTML / ar5iv / LaTeX 源码 / PDF / 本地文件的抓取与结构化流程。

## 2. deepseek-ai/deepseek-harness（DSH）

- 仓库：https://github.com/deepseek-ai/deepseek-harness
- 本插件遵循 DSH 的 Cordis 插件与 bundle patch 约定（`package.json` 的 `dsh.bundle.patch`、`ctx.tools.register`、`ctx.skills.register`），未复制其源码。

## 3. dsh-academic-research-skills（参考实现，未复制代码）

- 仓库：https://github.com/nullptr-DZF/dsh-academic-research-skills
- 参考了其「从技能目录读取 `SKILL.md` 并注册到 `ctx.skills`」的插件结构；实现代码为本项目独立编写。

## 4. 论文文本来源

- 论文元数据来自 arXiv API（`export.arxiv.org`），正文来自 arXiv HTML / ar5iv / arXiv e-print 源码 / arXiv PDF。
- 生成代码与报告仅用于学术复现与学习；论文版权归原作者所有。公开的 worked example 不包含论文全文（`paper.md`/`sections/`），需要时通过 `paper2code_fetch` 从 arXiv 获取。
