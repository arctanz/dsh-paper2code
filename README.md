# dsh-paper2code

> DeepSeek Harness（dsh）插件：输入一篇论文（arXiv 编号/链接或本地 PDF/TeX/Markdown），
> 输出**带引用锚定的可运行实现代码**与**中文复现报告**。

它解决学术复现里最常见的三个坑：

1. **模型瞎编实现细节** → 先做「歧义审计」，`SPECIFIED` 必须引用论文原句，`UNSPECIFIED` 必须如实标注默认选择；
2. **代码和论文对不上号** → 代码里每个关键实现都带 `§3.2, Eq. 4` 式引用锚点，工具自动扫描覆盖率并抓出悬空章节号；
3. **“实现好了”却跑不起来** → 在 `repo/` 里带超时运行最小可运行入口，记录退出码、日志与可核对数值，报告里如实呈现。

本插件**不需要任何 LLM API Key**：论文理解与代码生成由 dsh 智能体完成，插件提供技能编排 + 确定性工具链（Python 标准库，`pypdf` 可选）。

---

## 特性

- **零 npm 依赖**：插件入口只 `import` Node 内置模块；直接使用 dsh 的原生 ToolDefinition / Skill 契约。
- **核心零第三方依赖**：抓取解析、引文核验、锚定扫描、运行验证、报告生成只用 Python 标准库；仅当论文只能走 PDF 兜底时需要 `pypdf`。
- **抓取多级兜底**：arXiv HTML → ar5iv HTML → arXiv LaTeX 源码 → PDF（pypdf）；也支持本地 `.pdf` / `.tex` / `.md` / `.txt` / `.html`。
- **引文可核验**：`audit.json` 中的每条原文引文都会对照 `paper.md` 做精确 + 排版归一化（宽松）匹配，并核对标注章节是否与引文实际位置一致。
- **确定性中文报告**：`REPORT.md` 不含时间戳，相同输入得到相同报告，便于 diff 与评审。
- **离线可测**：仓库自带离线 fixture 与端到端测试；另有一篇真实论文的 worked example（Attention Is All You Need，不含论文全文）。

## 工作流程

```
用户：用 paper2code 复现 https://arxiv.org/abs/1706.03762
        │
        ▼  dsh 智能体加载技能 paper2code（skills/paper2code/SKILL.md）
┌─────────────────────────────────────────────────────────────────────┐
│ 1. paper2code_fetch        抓取解析 → workdir/{paper.md,paper.json, │
│                            sections/, equations.md, repo/ ...}       │
│ 2. 智能体写 contribution.md（核心贡献与最小范围）                    │
│ 3. 智能体写 audit.json      → paper2code_audit_check   引文核验      │
│ 4. 智能体写 repo/ 代码      → paper2code_anchor_check  锚定扫描      │
│ 5. 智能体跑最小入口         → paper2code_verify        运行验证      │
│    智能体写 checks.json（可选：数值核对）                            │
│ 6. paper2code_report        → REPORT.md + report.json                │
│ 7. 智能体用中文汇报产物路径、核验结果、未指定项与局限                 │
└─────────────────────────────────────────────────────────────────────┘
```

工作目录产物（默认 `./paper2code_out/<slug>/`）：

```
<workdir>/
  paper.md  paper.json           论文全文（Markdown 风格）与元数据/结构摘要
  sections/*.md                  按章节拆分的正文（含附录）
  equations.md tables.md figures.md algorithms.md
  contribution.md                ← 智能体写：核心贡献、最小范围、明确不实现
  audit.json                     ← 智能体写：歧义审计（SPECIFIED / PARTIALLY_SPECIFIED / UNSPECIFIED）
  audit_check.json               引文与结构核验结果
  repo/                          生成的实现仓库（带 §/Eq./Table/[UNSPECIFIED] 锚点）
  anchors.json                   引用锚定覆盖率与悬空章节检查
  run.json  logs/                运行验证结果与日志
  checks.json                    ← 智能体写（可选）：数值核对
  REPORT.md  report.json         中文复现报告
```

## 安装

前置要求：**Python 3.9+**（`pypdf` 可选：`pip install pypdf`，仅 PDF 兜底需要）、**Node 18+**、已安装 **dsh**。

在 dsh 的配置目录（或任意目录，用绝对路径）执行：

```bash
# 1) 把本插件作为本地 bundle 加入你的 profile（下面以 web 为例，替换为实际 profile 名）
npx @deepseek-ai/dsh plugin --profile web add ./dsh-paper2code

# 如果机器上已全局安装 dsh CLI，可省略 npx：
dsh plugin --profile web add ./dsh-paper2code
```

Windows 路径示例（PowerShell）：

```powershell
npx @deepseek-ai/dsh plugin --profile web add "C:\path\to\dsh-paper2code"
```

> 说明：本插件按 dsh 0.3.x 的 bundle patch 与工具/技能契约编写；当前在 dsh 0.2.2-rc.5 的 desktop profile 上实测加载、注册和工具调用通过。若你的 dsh 版本子命令参数略有差异，以 `npx @deepseek-ai/dsh plugin --help` 为准，或把本目录路径交给 dsh 智能体让它自行完成安装。

安装后启动 dsh，日志中应出现：

```
[paper2code] 就绪：已注册 paper2code 技能与 5 个工具（Python: python）
```

也可以让 dsh 智能体自行安装本插件：把本目录路径告诉它，它只需执行上面的 `plugin add` 命令。
需要卸载时：

```bash
npx @deepseek-ai/dsh plugin --profile web remove dsh-paper2code
```

### Python 路径配置（可选）

默认使用 `python`（Windows）/ `python3`（Linux/macOS）。如果解释器不在 PATH 或需要指定虚拟环境：

- 环境变量：`PAPER2CODE_PYTHON=/path/to/python`
- 或插件配置：`apply(ctx, { pythonPath: "/path/to/python" })`

自检命令（不经过 dsh 也能验证环境）：

```bash
python python/paper2code/cli.py doctor
```

## 使用

在 dsh 中直接说：

```text
用 paper2code 复现 https://arxiv.org/abs/1710.09412 ，MODE=minimal，FRAMEWORK=numpy
```

或只给编号：`用 paper2code 复现 2303.17651`。

可选参数（写进自然语言即可）：

| 参数 | 取值 | 说明 |
|---|---|---|
| `MODE` | `minimal`（默认）/ `full` / `educational` | 只做核心贡献 + 最小入口 / 加完整训练评估流水线 / 多注释解释 |
| `FRAMEWORK` | `pytorch`（默认）/ `numpy` | 无 torch 环境或极小论文可用 `numpy` |
| 本地文件 | `.pdf` / `.tex` / `.md` / `.txt` / `.html` | 例如“用 paper2code 复现 D:\papers\mypaper.pdf” |

### 工具列表

| 工具 | 作用 | 关键输出 |
|---|---|---|
| `paper2code_fetch` | 抓取并解析论文，初始化工作目录 | `workdir`（绝对路径）、章节/公式/表格/图/算法摘要、官方代码链接 |
| `paper2code_audit_check` | 校验 `audit.json`：字段、四类覆盖、逐条引文是否真实出现在论文中、章节是否标对 | `passed`、`errors`、`warnings`、`summary` |
| `paper2code_anchor_check` | 扫描 `repo/` 代码锚点（`§`/`Eq.`/`Table`/`[UNSPECIFIED]` 等）与悬空章节号 | `coverage`、`unanchored_files`、`dangling_anchors` |
| `paper2code_verify` | 在 `repo/` 下执行命令（可选 setup 安装），带超时、日志与诊断提示 | `passed`、`exit_code`、`output_tail`、`hints`、`log_file` |
| `paper2code_report` | 生成确定性中文 `REPORT.md` 与 `report.json` | `overall_status`、`checks`、`report_path` |

### 审计与锚定约定（工具强制校验的部分）

`audit.json`（智能体撰写）：

```json
{
  "items": [
    {
      "id": "A2",
      "category": "architecture",
      "item": "注意力头数与每头维度",
      "status": "SPECIFIED",
      "decision": "h = 8，d_k = d_v = d_model / h = 64",
      "evidence": { "section": "3.2.2", "quote": "In this work we employ $h=8$ parallel attention layers, or heads." }
    },
    {
      "id": "A5",
      "category": "architecture",
      "item": "LayerNorm epsilon",
      "status": "UNSPECIFIED",
      "decision": "eps = 1e-6",
      "assumption": "论文未说明 epsilon，取常见默认值",
      "alternatives": ["1e-5（PyTorch 默认）", "1e-8"]
    }
  ]
}
```

- 类别：`architecture` / `training` / `data` / `evaluation`（可加 `other`），**四类各至少 1 条**；
- `SPECIFIED` / `PARTIALLY_SPECIFIED` 必须有 `evidence.quote`（从 `paper.md` 逐字复制、≥ 15 字符的连续英文片段），校验器先精确匹配、再做忽略排版差异（换行断词、连字符、标点、强调符）的宽松匹配；
- 依据官方代码时可写 `evidence: { "source": "official_code", "url": "..." }`；
- `UNSPECIFIED` 不需要引文，要求 `decision` 写明默认值，并建议给出 `alternatives`；
- 引文实际所在章节与 `evidence.section` 不一致时给出 `section_mismatch` 告警（支持父章节，如引文在 §3.2.1 写 §3.2 可通过）。

生成代码中的锚点（`paper2code_anchor_check` 扫描 `.py` / `.ipynb` / `.yaml` / `.yml`）：

```python
# §3.2.1, Eq. 1 — Attention(Q, K, V) = softmax(Q K^T / sqrt(d_k)) V
# Table 2 — d_model = 512, h = 8, d_ff = 2048
# Algorithm 1 — 按伪代码更新一阶/二阶矩
# [UNSPECIFIED] LayerNorm epsilon 取 1e-6（备选 1e-5 / 1e-8）
```

`checks.json`（可选数值核对，`paper2code_report` 汇总）：`items[]` 每项含 `name`、`paper_value`、`paper_source`、`observed_value`、`status`（`match` / `mismatch` / `not_run`）、`note`。

## Worked example：Attention Is All You Need

仓库内附一篇真实论文从抓取到报告的主要产物（论文正文因许可原因不随仓库分发）：
[examples/worked-attention-1706.03762/REPORT.md](examples/worked-attention-1706.03762/REPORT.md)

| 项目 | 结果 |
|---|---|
| 抓取 | 论文 1706.03762，arXiv 官方 HTML，41,031 字符，25 个章节，3 条编号公式，5 个表格块，5 张图 |
| 歧义审计 | 16 项（architecture 7 / training 5 / data 2 / evaluation 2）；SPECIFIED 11、PARTIALLY_SPECIFIED 1、UNSPECIFIED 4 |
| 引文核验 | 12 条引文全部在原文中检出（精确匹配），0 条未检出，0 条告警 |
| 引用锚定 | 6/6 个代码/配置文件含锚点，覆盖率 100%，81 个锚点，0 处悬空章节 |
| 运行验证 | `python smoke_test.py`（numpy、CPU、玩具维度）通过，退出码 0，约 1.1 秒 |
| 数值核对 | 7 项：一致 6、不一致 0、未运行 1（WMT 2014 BLEU 28.4 如实标为 `not_run`） |
| 综合状态 | **通过** |

样例目录结构：`examples/worked-attention-1706.03762/`（包含 `audit.json`、`repo/`、`REPORT.md` 等主要产物，不含 `paper.md` 和 `sections/`）。

> 论文 *Attention Is All You Need* 使用 arXiv.org perpetual non-exclusive license，不属于本仓库的 MIT 许可，因此示例不随仓库分发全文。需要重新运行引文核验或复现时，先用 `paper2code_fetch 1706.03762` 获取论文；详见示例目录中的 README。

## 测试论文

已实测抓取并给出难度分级的论文清单（含实测抽取统计与适用场景）见 [docs/test-papers.md](docs/test-papers.md)。速览：

| 难度 | 论文 | arXiv | 适合验证 |
|---|---|---|---|
| ★ | mixup: Beyond Empirical Risk Minimization | 1710.09412 | 最快全链路冒烟（1 条公式，numpy 可跑） |
| ★★ | Auto-Encoding Variational Bayes (VAE) | 1312.6114 | 无官方代码时的审计与 `UNSPECIFIED` |
| ★ | Adam: A Method for Stochastic Optimization | 1412.6980 | 旧论文 PDF 兜底路径与局限说明 |
| ★★★ | Attention Is All You Need | 1706.03762 | 对照仓库内 worked example |
| ★★★ | Neural Collaborative Filtering | 1708.05031 | 训练/数据类审计、负采样等未指定项 |
| ★★★ | LoRA | 2106.09685 | 公式锚点、缩放系数等训练配置审计 |
| ★★★★ | DDPM | 2006.11239 | 多公式（26）与算法框（4）的锚定压力测试 |
| ★★★★ | Self-Refine | 2303.17651 | 长附录/prompt 类论文、诚实标注无法本地运行的项 |
| ★★★★ | ReAct | 2210.03629 | 无编号公式、依赖 LLM/工具 mock 的方法 |

## 目录结构

```
dsh-paper2code/
├── package.json            dsh bundle 声明（dsh.bundle.patch → cordis.patch.yml）
├── cordis.patch.yml        插件挂载 patch（id: paper2code, name: dsh-paper2code）
├── index.js                插件入口：注册 1 个技能 + 5 个工具（零 npm 依赖）
├── locale/                 插件管理页的中英文标题与描述
├── icon.svg                插件图标（36×36，原创 SVG）
├── skills/paper2code/
│   ├── SKILL.md            技能正文（7 步流程、audit.json 规范、硬规则）
│   └── references/         01_audit_schema.md / 02_codegen_rules.md / 03_guardrails.md
├── python/paper2code/
│   ├── cli.py              子命令入口（doctor/fetch/audit-check/anchor-check/verify/report）
│   ├── fetch.py            arXiv 元数据 + HTML/LaTeX/PDF 抽取 + 本地文件 + 提及代码仓库候选
│   ├── structure.py        章节 / 编号公式 / 表格 / 图 / 算法框抽取
│   ├── audit.py            歧义审计校验与引文核验
│   ├── anchors.py          引用锚定扫描与悬空章节检查
│   ├── verify.py           带超时/日志/诊断提示的运行验证
│   ├── report.py           确定性中文报告生成
│   └── common.py           JSON、文本归一化、引文索引、章节匹配
├── tests/
│   ├── test_pipeline.py    22 个离线 Python 测试（unittest）
│   ├── test_plugin.mjs     Node 插件注册 + Node→Python 桥接测试
│   └── fixtures/           mini_paper.md / .tex / .html
├── examples/worked-attention-1706.03762/   真实论文 worked example（不含正文）
├── docs/test-papers.md     测试论文清单（已实测）
├── SECURITY.md             执行边界、网络/数据与安全使用清单
├── THIRD_PARTY_NOTICES.md  第三方来源与许可
└── LICENSE                 MIT
```

## 测试与开发

```bash
# Python 流水线离线测试（不访问网络）
python -m unittest discover -s tests -p "test_*.py" -v

# Node 插件注册与桥接测试（会调用本地 Python，仍不访问网络）
node tests/test_plugin.mjs

# 或一次跑完
npm test
```

Python CLI 也可独立使用（输出均为单个 JSON 对象）：

```bash
python python/paper2code/cli.py doctor
python python/paper2code/cli.py fetch 1706.03762 --workdir ./paper2code_out/attention
python python/paper2code/cli.py audit-check ./paper2code_out/attention
python python/paper2code/cli.py anchor-check ./paper2code_out/attention
python python/paper2code/cli.py verify ./paper2code_out/attention --command "python smoke_test.py" --timeout 120
python python/paper2code/cli.py report ./paper2code_out/attention
```

## 设计说明与已知局限

- **不做「论文全文塞给 LLM 生成一切」**：审计、锚定、运行、报告都是可复现的确定性步骤；智能体只负责它擅长的阅读、判断与写代码，因此每一步都能被复核。
- **核验的是“一致性 + 最小可运行性”**，不是完整复现：不下载数据集、不训练完整模型、不复现论文全部指标；报告第 7 节会明确写出这点。
- **PDF 兜底是降级路径**：`pypdf` 抽取的公式可能乱序或丢编号，报告会提示对照原文；优先使用有 HTML 或 LaTeX 源码的论文。
- **旧论文的 LaTeX 源码可能只有 PDF**（如 Adam 2014）：此时自动退到 PDF；若既无 HTML 又无可用源码且未安装 `pypdf`，抓取会失败并给出安装提示。
- **公式编号重建**：HTML 路径直接读取版面编号（如 `(1)`、`(3)`）；LaTeX 源码路径按 `equation`/`align` 顺序重建编号（跳过 `\nonumber`），极端情况可能与印刷版有出入。
- **代码仓库链接是启发式抽取**：来自论文正文与 arXiv 摘要页，可能混入无关仓库；报告会以“论文提及的代码仓库（自动抽取，供核对）”列出，技能要求智能体自行确认官方性。官方代码只用于解决歧义（`[FROM_OFFICIAL_CODE]`），不能替代论文引文。
- **中英文输出**：流程说明、报告与技能为中文；论文引文保持英文原文（核验依赖逐字匹配）。

## 安全边界

详细说明见 [SECURITY.md](SECURITY.md)。

- `paper2code_verify` 会在 `<workdir>/repo` 下以当前用户权限执行 shell 命令；超时、日志和进程树清理只用于可靠性，**不是沙箱隔离**，也不会自动经过 DSH 的 sandbox。
- `paper2code_fetch` 会从 arXiv 等来源下载论文文本和元数据；模型生成的代码可能读写文件、访问网络或安装依赖。
- 请只在可接受的本地环境中运行，并在执行前阅读 `command`、检查生成的 audit/checks 与报告。论文文本可能包含提示注入，应按不可信数据处理。

## 致谢与许可

- 工作流与防幻觉理念改编自 [PrathamLearnsToCode/paper2code](https://github.com/PrathamLearnsToCode/paper2code)（MIT），详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
- 插件结构遵循 [deepseek-ai/deepseek-harness](https://github.com/deepseek-ai/deepseek-harness) 的 Cordis 插件与 bundle patch 约定。
- 本项目原创代码与文档采用 MIT 许可，见 [LICENSE](LICENSE)。
