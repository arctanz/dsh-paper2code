---
name: paper2code
description: 将 arXiv 论文（编号/链接，或本地 PDF/TeX/Markdown）复现为带引用锚定的可运行 Python 实现，并输出中文复现报告。当用户说“复现这篇论文”“实现这篇论文”“paper2code”“把这篇论文变成代码”“跑通这篇论文”或直接粘贴 arXiv 链接/编号时触发。
---

# paper2code：从论文到可运行实现与复现报告

你（dsh 智能体）负责**阅读论文、做歧义审计、编写实现代码、修复运行问题**；
插件工具负责确定性工作：抓取解析（`paper2code_fetch`）、引文核验（`paper2code_audit_check`）、
引用锚定扫描（`paper2code_anchor_check`）、带超时运行（`paper2code_verify`）、中文报告生成（`paper2code_report`）。
所有工具都返回 JSON 字符串，请解析后按流程推进。

## 输入解析

- `SOURCE`：arXiv 编号（如 `1706.03762`、`2303.17651v2`）、arXiv 链接（abs/pdf/html），或本地文件路径（`.pdf` / `.tex` / `.md` / `.txt` / `.html`）。
- `MODE`（可选，默认 `minimal`）：
  - `minimal`：只实现核心贡献 + 最小可运行入口；
  - `full`：核心贡献 + 完整训练/数据/评估流水线；
  - `educational`：同 `minimal`，但增加解释性注释。
- `FRAMEWORK`（可选，默认 `pytorch`）：`pytorch` 或 `numpy`（环境没有 torch、或论文极小适合纯 numpy 时）。

## 工作目录约定

调用 `paper2code_fetch` 后，所有产物都在返回的 `workdir` 下（请使用它返回的**绝对路径**）：

```
<workdir>/
  paper.md                     论文全文（Markdown 风格，含章节标题与编号公式）
  paper.json                   元数据、抽取方式、章节/公式/表格/图/算法摘要、论文提及的代码仓库候选
  sections/*.md                按章节拆分的正文（sections/index.json 为索引）
  equations.md tables.md figures.md algorithms.md
  contribution.md              ← 你写：核心贡献与实现范围
  audit.json                   ← 你写：歧义审计
  audit_check.json             ← paper2code_audit_check 生成
  repo/                        ← 你写：生成的实现仓库
  anchors.json                 ← paper2code_anchor_check 生成
  run.json  logs/              ← paper2code_verify 生成
  checks.json                  ← 你写（可选）：数值核对
  REPORT.md  report.json       ← paper2code_report 生成
```

## 流程（严格按序，不要跳步）

### 第 1 步：抓取论文

调用 `paper2code_fetch({ source })`（可选 `workdir`）。
读取返回的 `workdir`、`section_ids`、`extraction.method`、`official_code`（自动抽取的候选仓库，需自行确认官方性），然后阅读：

1. `paper.json` 的标题、摘要、章节列表；
2. `sections/*.md`：摘要、引言、方法、实验/实现细节、**附录**（超参数最常藏在附录、脚注与图表标题里）；
3. 需要公式/表格/算法时看 `equations.md`、`tables.md`、`figures.md`、`algorithms.md`；
4. 引文必须从 `paper.md` 或 `sections/*.md` **逐字复制**。

若抽取方式是 PDF 文本（`pdf-pypdf`/`local-pdf`），公式可能有排版损失：引用公式编号前先对照原文核对；优先引用正文中清晰的英文句子。

### 第 2 步：确定核心贡献

写 `<workdir>/contribution.md`（中文，不超过 30 行），包含：

- 论文类型：架构 / 训练方法 / 推理技术 / 分析或理论；
- 一句话核心贡献；
- 必须实现的最小范围（哪些模块与公式）；
- 明确**不实现**的内容（基线方法、数据集下载、分布式训练、完整实验网格等）。

### 第 3 步：歧义审计（防幻觉核心）

先读 `references/01_audit_schema.md`（相对本技能目录）。逐项检查架构、训练、数据、评估四类细节，
写出 `<workdir>/audit.json`：

```json
{
  "items": [
    {
      "id": "A1",
      "category": "architecture",
      "item": "LayerNorm epsilon",
      "status": "SPECIFIED",
      "decision": "eps = 1e-6",
      "evidence": { "section": "3.1", "quote": "逐字复制自论文原文的连续英文片段" },
      "assumption": "",
      "alternatives": []
    },
    {
      "id": "T2",
      "category": "training",
      "item": "dropout placement",
      "status": "PARTIALLY_SPECIFIED",
      "decision": "在注意力权重与 FFN 输出后各做一次 dropout",
      "evidence": { "section": "4.1", "quote": "论文中确实出现但表述含糊的原句" },
      "assumption": "论文只说使用 dropout，未说明位置；按常见实现放置",
      "alternatives": ["仅对注意力权重做 dropout"]
    },
    {
      "id": "D1",
      "category": "data",
      "item": "batch size",
      "status": "UNSPECIFIED",
      "decision": "smoke test 使用 batch_size = 4",
      "assumption": "论文未给出 batch size，取较小值便于 CPU 运行",
      "alternatives": ["32", "按论文 Table 2 若存在"]
    }
  ]
}
```

**硬规则（`paper2code_audit_check` 会逐条校验）：**

- `status` 只能是 `SPECIFIED` / `PARTIALLY_SPECIFIED` / `UNSPECIFIED`；
- `category` 取 `architecture` / `training` / `data` / `evaluation`（可另加 `other`），**四类每类至少 1 条**；
- `SPECIFIED` 与 `PARTIALLY_SPECIFIED` 必须提供 `evidence.quote`：从 `paper.md` 原样复制的**连续英文片段**（≥ 15 个字符，不改写、不拼接、不翻译），并填写 `evidence.section`（引文所在章节编号，如 `"3.1"`、`"A"`、`"abstract"`；引文出现多处的写最精确的一处）；
- `UNSPECIFIED` **不要编造引文**：`decision` 写明采用的默认值，`alternatives` 至少列 1 个常见备选；
- 若依据来自官方代码而非论文：`evidence` 写 `{ "source": "official_code", "url": "..." }`，并在 `decision` 开头标注 `[FROM_OFFICIAL_CODE]`；
- 每个 `decision` 必须非空；被审计细节名称写在 `item` 字段。

写完后调用 `paper2code_audit_check({ workdir })`。若 `passed=false`，按 `errors` 逐条修正（引文未检出就回到 `paper.md` 搜索并逐字复制；缺类别就补条目），再次调用，直到 `passed=true`（最多 3 轮；仍不通过则在最终答复中如实说明）。

### 第 4 步：生成实现代码（`<workdir>/repo/`）

先读 `references/02_codegen_rules.md` 与 `references/03_guardrails.md`。按依赖顺序生成：

```
repo/
  configs/base.yaml        所有超参数（每个参数注释出处 § 或 [UNSPECIFIED]）
  src/utils.py             共享工具（掩码、位置编码等；只放多处复用的）
  src/model.py             模型/算法主体
  src/loss.py              损失函数（对应论文公式）
  src/data.py              Dataset 骨架 + 数据获取说明（不自动下载）
  src/evaluate.py          指标计算
  src/train.py             训练循环（minimal 模式下可只做一步前向/反向示例）
  requirements.txt         依赖（仅列真正用到的）
  REPRODUCTION_NOTES.md    由 audit.json 整理的人读说明（歧义审计、未指定选择）
  README.md                论文信息、实现范围、运行方法
  smoke_test.py（或 src/demo.py）  最小可运行入口：CPU 玩具规模，打印 1–3 个可核对数值
```

**硬规则（`paper2code_anchor_check` 会校验）：**

- 每个类、非平凡函数、关键实现选择都要有**引用锚点注释**：
  - 章节：`# §3.2 — "原文要点"` 或 `# Sec. 3.1 — ...`
  - 公式：`# §3.2, Eq. 4 — ...`、`# Eq. (2) — ...`
  - 表格/图/算法/附录：`# Table 2 — ...`、`# Figure 1 — ...`、`# Algorithm 1 — ...`、`# Appendix A — ...`
  - 章节号/附录字母必须真实存在于 `paper.json` 的 `structure.sections`（否则算悬空锚点）；
- 论文未指定的选择，在代码对应行标注 `# [UNSPECIFIED] ...`（与 `audit.json` 一致）；
  部分指定用 `# [PARTIALLY_SPECIFIED] ...`；推断用 `# [ASSUMPTION] ...`；来自官方代码用 `# [FROM_OFFICIAL_CODE] ...`；
- 超参数集中在 `configs/base.yaml`，代码里不写魔法数字；张量操作写形状注释；变量名尽量沿用论文记号；
- 中文注释可以，但代码标识符与字符串用英文；
- **不要**：实现基线方法、下载/内嵌数据集、写分布式训练/实验跟踪/复杂 CLI、写大量单元测试、实现论文未描述的“顺手功能”；
- 不静默假设：论文没写的要么标明 `[UNSPECIFIED]`，要么留 TODO；
- `smoke_test.py`（最小入口）必须在 **CPU、玩具维度** 下可运行，不联网、不读外部数据集，并打印可核对的数值（如输出形状、损失值、一步更新后的参数变化）。
  - 有 torch 时用 torch；环境无 torch 或你想让入口零依赖时，用 numpy/标准库实现等价的小示例；
  - 若 `requirements.txt` 需要 torch，而当前环境未安装，优先让 `smoke_test.py` 仅依赖标准库/numpy 跑通，把 torch 版本放在 `src/` 中并在 README 说明。

生成后调用 `paper2code_anchor_check({ workdir })`。若 `passed=false`，按 `unanchored_files` 补齐锚点、按 `dangling_anchors` 修正不存在的章节号，再次检查直到通过。

### 第 5 步：运行验证与修复

1. 调用 `paper2code_verify({ workdir, command: "python smoke_test.py", timeout_sec: 120 })`（脚本名以你实际生成的为准）；
2. 若输出缺少依赖（`hints` 会提示）：
   - 轻量依赖（如 numpy）可先 `setup: "python -m pip install -r requirements.txt"` 再跑；
   - 大型依赖（torch）下载慢或失败时，把最小入口改为仅依赖标准库/numpy，并保留 torch 版代码；
3. 若失败：阅读 `output_tail`、`hints` 与 `logs/verify.log`，修复 `repo/` 中的代码后重跑，直到 `passed=true`，或确认是环境限制（在最终答复与报告中如实说明）；
4. 成功后（推荐）：把输出中能与论文对照的数值写入 `<workdir>/checks.json`：

```json
{
  "items": [
    {
      "name": "单步参数更新方向",
      "paper_value": "参数沿负梯度方向移动",
      "paper_source": "§2, Algorithm 1",
      "observed_value": "theta 更新后损失下降 0.123",
      "status": "match",
      "note": "玩具二次函数上验证"
    }
  ]
}
```

`status` 取 `match` / `mismatch` / `not_run`。不要伪造一致：没有真正对照过就写 `not_run` 或不写该文件。

### 第 6 步：生成报告

调用 `paper2code_report({ workdir })`，读取生成的 `REPORT.md`。
若 `overall_status` 不是 `passed`，优先修复可修复项（未通过的引文、锚点、运行失败或数值不一致），然后重新运行对应检查与 `paper2code_report`。

### 第 7 步：向用户汇报（中文，简洁）

- 论文标题与核心贡献（1–2 句）；
- 产物路径：`<workdir>/repo/`、`<workdir>/REPORT.md`（以及最重要的 2–4 个源码/说明文件）；
- 核验结果：歧义审计（N 项、引文已验证 X/Y）、锚定覆盖率、运行命令与退出码、数值核对情况；
- 未指定项与局限：最重要的 2–3 条（如 UNSPECIFIED 项、PDF 抽取限制、环境限制）；
- **不要夸大**：不得声称复现了论文全部实验指标。

## 参考文档（相对本技能目录）

- `references/01_audit_schema.md` — 歧义审计清单（架构/训练/数据/评估）与字段说明
- `references/02_codegen_rules.md` — 代码生成、引用锚定与最小可运行入口规范
- `references/03_guardrails.md` — 防幻觉、范围控制与“写得差的论文”处理

## 常见错误

- 引文是“改写/概括”而不是原文 → `audit_check` 报 `unverified_quote`。回到 `paper.md` 搜索关键词，复制整句。
- 引文跨越了章节边界或公式 → 复制单个章节内的一句话，避免跨行拼接 `$...$`。
- 锚点写了论文中不存在的章节（如凭印象写 `§3.4`）→ 先查 `paper.json` 的 `structure.sections` 再写锚点。
- 最小入口依赖大数据集或长训练 → 改成玩具张量/合成数据/两步训练，保证 CPU 几秒内结束。
- 把 `checks.json` 写成全 `match` 但没有实际对照 → 违反诚实原则；不确定就 `not_run`。
