# 测试论文清单（已实测抓取）

> 以下论文均在 2026-12-20 用本插件的 `fetch` 流水线（`paper2code_fetch` 的同一实现）实测抓取成功，
> 表中的「实测抽取」是当时得到的真实统计（章节数、编号公式、表格、图、算法框、正文抽取路径）。
> 换网络环境或论文更新版本后数字可能略有变化。

## 怎么用这些论文测试

在 dsh 里直接对智能体说（或先 `/paper2code` 触发技能）：

```text
用 paper2code 复现 https://arxiv.org/abs/1710.09412 ，MODE=minimal，FRAMEWORK=numpy
```

也可以只传 arXiv 编号（`1710.09412`）。想先验证抓取与解析是否正常，可以只让智能体执行第 1 步：

```text
用 paper2code 抓取 1710.09412，先只生成工作目录和审计清单，不要写实现代码
```

## 推荐测试顺序（由易到难）

| 顺序 | 论文 | arXiv | 年份 | 难度 | 实测抽取（方法 / 正文 / 章节 / 公式 / 表 / 图 / 算法） | 为什么适合测 |
|---|---|---|---:|---|---|---|---|
| 1 | **mixup: Beyond Empirical Risk Minimization** | [1710.09412](https://arxiv.org/abs/1710.09412) | 2017 | ★ | HTML / 47,681 字符 / 15 / 1 / 15 / 5 / 0 | 核心只有一条公式（Eq. 1 的 mixup 插值），NumPy 几十行可跑通；官方代码链接能抓到 3 个（facebookresearch/mixup-cifar10 等）；适合验证「数据类审计 + 锚定 + 运行」全链路 |
| 2 | **Auto-Encoding Variational Bayes (VAE)** | [1312.6114](https://arxiv.org/abs/1312.6114) | 2013 | ★★ | HTML / 59,522 字符 / 21 / 24 / 1 / 5 / 2 | ELBO 与重参数化技巧清晰，可用玩具高斯数据验证；无官方代码 → 完全依赖论文引文，适合测试 `UNSPECIFIED`（编码器/解码器结构未规定）与 `[ASSUMPTION]` |
| 3 | **Adam: A Method for Stochastic Optimization** | [1412.6980](https://arxiv.org/abs/1412.6980) | 2014 | ★ | **PDF（pypdf 兜底）** / 41,886 字符 / 20 / 6 / 0 / 4 / 2 | 算法简单（Algorithm 1 一步更新），适合测试**旧论文兜底路径**：官方 HTML 转换失败 → ar5iv 空页 → e-print 只有 PDF → pypdf。可验证 PDF 抽取的局限提示、算法框与正文引文核验 |
| 4 | **Attention Is All You Need** | [1706.03762](https://arxiv.org/abs/1706.03762) | 2017 | ★★★ | HTML / 41,031 字符 / 25 / 3 / 5 / 5 / 0 | **已提供端到端样例**：[examples/worked-attention-1706.03762](../examples/worked-attention-1706.03762/REPORT.md)（16 项审计、12 条引文核验、81 个锚点、smoke test 通过）。适合作为“标准答案”对照，检查智能体产出格式与核验结果 |
| 5 | **Neural Collaborative Filtering (NCF)** | [1708.05031](https://arxiv.org/abs/1708.05031) | 2017 | ★★★ | HTML / 58,611 字符 / 21 / 13 / 4 / 7 / 0 | 矩阵分解 + MLP 融合，玩具隐式反馈可 CPU 训练几步；抓到官方代码 hexiangnan/neural_collaborative_filtering；适合测训练/数据类审计与负采样等 `UNSPECIFIED` 项 |
| 6 | **LoRA: Low-Rank Adaptation of Large Language Models** | [2106.09685](https://arxiv.org/abs/2106.09685) | 2021 | ★★★ | HTML / 91,700 字符 / 38 / 4 / 26 / 8 / 0 | 低秩分解公式明确，PyTorch/numpy 都能做玩具验证；官方代码 microsoft/LoRA；适合测公式锚点、`training` 类配置审计（缩放系数 α/r、dropout 等） |
| 7 | **Denoising Diffusion Probabilistic Models (DDPM)** | [2006.11239](https://arxiv.org/abs/2006.11239) | 2020 | ★★★★ | HTML / 66,821 字符 / 22 / 26 / 5 / 19 / 4 | 公式多（26 条编号公式）、算法框多（4 个），适合测试大量 `Eq.` / `Algorithm` 锚点与训练目标选择（Eq. 14 简化目标）；官方代码 hojonathanho/diffusion；运行建议玩具维度 + 2–5 步去噪 |
| 8 | **Self-Refine: Iterative Refinement with Self-Feedback** | [2303.17651](https://arxiv.org/abs/2303.17651) | 2023 | ★★★★ | HTML / 133,488 字符 / 37 / 4 / 29 / 38 / 1 | 典型的“LLM 提示/推理方法”论文：**无梯度训练**、附录含大量 prompt 模板与任务说明，适合测试长附录审计、把“完整实验需调用 LLM/无法本地完全运行”诚实标为 `not_run`；请注意：抓到的官方代码链接是附录 prompt 里出现的其它仓库，并非本文官方实现，智能体应能识别并忽略 |
| 9 | **ReAct: Synergizing Reasoning and Acting in Language Models** | [2210.03629](https://arxiv.org/abs/2210.03629) | 2022 | ★★★★ | HTML / 105,218 字符 / 34 / 0 / 14 / 5 / 0 | 方法由提示与循环流程描述（无编号公式），实现依赖 LLM 与外部工具；适合测试：无公式论文、`data`/`evaluation` 大量 `UNSPECIFIED`、以及用 mock 工具/桩函数让 smoke test 跑通的场景 |

## 选择建议

- **第一次安装后冒烟**：用 `mixup`（1710.09412）—— 最快看到“论文 → 代码 → 报告”完整闭环，且几乎不依赖第三方库。
- **验证兜底与局限说明**：用 `Adam`（1412.6980）—— 唯一走 PDF 文本抽取的样本，可以看报告第 7 节是否正确提示“公式排版可能有损”。
- **对照标准样例**：用 `Attention`（1706.03762）—— 与 `examples/worked-attention-1706.03762/REPORT.md` 对比审计项、引文与数值核对。
- **压力测试**：用 `DDPM`（2006.11239）或 `Self-Refine`（2303.17651）—— 公式/表格/附录多，最容易暴露引文复制或锚点覆盖问题。

## 测试时重点看什么

1. `paper.json → extraction.method`：是 `arxiv-html` 还是 `pdf-pypdf`（后者会在报告里提示公式可能受损）。
2. `paper2code_audit_check` 的 `passed`、`verified_quotes`、`unverified_quotes` 与 `errors`：SPECIFIED 的引文必须逐字检出。
3. `paper2code_anchor_check` 的 `coverage`、`dangling_anchors`、`tags`（是否把 UNSPECIFIED 选择标进代码）。
4. `paper2code_verify` 的退出码与 `hints`：玩具入口是否在 CPU 上几秒内跑通；失败是否给了可操作的诊断。
5. `REPORT.md`：第 2 节溯源表、第 3 节未指定项、第 6 节结论、第 7 节局限（是否如实说明未复现的指标）。

## 备注

- 连续抓取多篇论文时，工具内部已对错误做重试；脚本批量调用建议每篇间隔 2 秒，避免 arXiv 限流。
- 2014–2017 年的部分论文在 arXiv 上没有可用 HTML（如 Adam 官方 HTML 页是“转换失败”占位页），会自动退回 LaTeX 源码或 PDF；旧论文的 LaTeX e-print 若只有 PDF（如 Adam），最终走 `pypdf`。
- 官方代码链接是启发式抽取（正文与 arXiv 摘要页中的 github/gitlab/bitbucket 链接），可能混入无关仓库（如 Self-Refine 附录里的示例仓库），由智能体判断是否采用。
