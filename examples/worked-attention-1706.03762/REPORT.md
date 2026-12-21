# 复现报告：Attention Is All You Need

| 项目 | 内容 |
|---|---|
| 论文 | Attention Is All You Need |
| 作者 | Ashish Vaswani, Noam Shazeer, Niki Parmar, Jakob Uszkoreit, Llion Jones, Aidan N. Gomez, Lukasz Kaiser, Illia Polosukhin |
| arXiv | [1706.03762](https://arxiv.org/abs/1706.03762) · 发表 2017-06-12 · 分类 cs.CL, cs.LG |
| 正文抽取方式 | arXiv 官方 HTML（41031 字符） |
| 结构 | 25 个章节 · 3 条编号公式 · 5 个表格块 · 5 张图 · 0 个算法框 |
| 论文提及的代码仓库（自动抽取，供核对） | <https://github.com/tensorflow/tensor2tensor> |

## 1. 复现范围与核心贡献

- **论文类型**：架构（序列转导模型）
- **一句话贡献**：提出 Transformer——完全基于注意力机制、不含循环与卷积的编码器-解码器架构。
- **最小实现范围**：
  1. Scaled Dot-Product Attention（§3.2.1, Eq. 1）
  2. Multi-Head Attention（§3.2.2）
  3. Position-wise Feed-Forward Network（§3.3, Eq. 2）
  4. Sinusoidal Positional Encoding（§3.5）
  5. Encoder Layer：两个子层 + 残差 + LayerNorm（§3.1）
  6. Label Smoothing 损失（§5.4）
- **明确不实现**：
  - 完整 Encoder/Decoder 堆叠与掩码解码器（仅保留 encoder 层作为最小示例）
  - WMT 2014 数据下载、BPE/word-piece 词表、完整训练与 BLEU 评测
  - 8×P100 训练调度复现
- **运行方式**：`python smoke_test.py`（CPU、numpy、玩具维度，几秒内完成）

### 生成文件清单

| 文件 | 行数 | 锚点 | 章节 | 公式 | 表格/图/算法 | 状态标记 |
|---|---:|---:|---:|---:|---:|---|
| `configs/base.yaml` | 34 | 17 | 17 | 0 | 0 | UNSPECIFIED×8 |
| `smoke_test.py` | 96 | 17 | 13 | 4 | 0 | UNSPECIFIED×1 |
| `src/__init__.py` | 5 | 1 | 1 | 0 | 0 | — |
| `src/data.py` | 53 | 8 | 8 | 0 | 0 | UNSPECIFIED×1 |
| `src/loss.py` | 36 | 5 | 5 | 0 | 0 | ASSUMPTION×1 |
| `src/model.py` | 177 | 33 | 29 | 4 | 0 | ASSUMPTION×1、UNSPECIFIED×3、PARTIALLY_SPECIFIED×1 |

## 2. 实现决策溯源表

下表逐条列出 `audit.json` 中的实现决策及其论文依据；引文核验由 `paper2code_audit_check` 对照 `paper.md` 完成。

| # | 类别 | 审计项 | 状态 | 实现决策 | 论文依据（章节 + 原文引文） | 引文核验 | 备选 / 假设 |
|---|---|---|---|---|---|---|---|
| A1 | architecture | Encoder/Decoder 层数与子层组成 | SPECIFIED | Encoder 与 Decoder 各 N=6 层；每个 Encoder 层包含多头自注意力与前馈两个子层，并采用 LayerNorm(x + Sublayer(x)) | §3.1 — “The first is a multi-head self-attention mechanism, and the second is a simple, position-wise fully connected feed-forward network.” | ✓ 已检出 | — |
| A2 | architecture | 注意力头数与每头维度 | SPECIFIED | h = 8，d_k = d_v = d_model / h = 64 | §3.2.2 — “In this work we employ $h=8$ parallel attention layers, or heads. For each of these we use $d_{k}=d_{v}=d_{\text{model}}/h=64$.” | ✓ 已检出 | — |
| A3 | architecture | 前馈网络结构与维度 | SPECIFIED | 两层线性变换 + 中间 ReLU；d_model = 512，d_ff = 2048 | §3.3 — “This consists of two linear transformations with a ReLU activation in between.” | ✓ 已检出 | — |
| A4 | architecture | 位置编码方式 | SPECIFIED | 使用不同频率的正弦/余弦函数：PE(pos,2i)=sin(pos/10000^(2i/d_model))，PE(pos,2i+1)=cos(...) | §3.5 — “In this work, we use sine and cosine functions of different frequencies” | ✓ 已检出 | — |
| A5 | architecture | LayerNorm epsilon | UNSPECIFIED | LayerNorm 中 eps = 1e-6 | —（论文未指定） | —（无需引文） | 假设：论文给出了 Post-LN 结构（LayerNorm(x + Sublayer(x))），但未说明 epsilon，取常见默认值 1e-6；备选：1e-5（PyTorch 默认）；1e-8 |
| A6 | architecture | 多头注意力的张量拆分实现 | PARTIALLY_SPECIFIED | 把 d_model 线性投影到 h×d_k 后 reshape/transpose 成 h 个头并行计算，再拼接后投影 W^O | §3.2.2 — “Instead of performing a single attention function with $d_{\text{model}}$-dimensional keys, values and queries, we found it beneficial to linearly project the queries, keys and va…” | ✓ 已检出 | 假设：论文只给出 MultiHead 的数学定义与投影矩阵形状，未规定具体张量拆分/拼接写法；采用与公式等价的标准 reshape+transpose 实现；备选：为每个头单独定义线性层再拼接 |
| A7 | architecture | 参数初始化方案 | UNSPECIFIED | 玩具 numpy 实现采用 N(0, 1/sqrt(d_in)) 缩放随机初始化；PyTorch 版本可用 Xavier uniform | —（论文未指定） | —（无需引文） | 假设：论文未说明线性层与 embedding 的初始化细节，采用常见缩放随机初始化；备选：Xavier uniform（PyTorch nn.Linear 默认）；Kaiming normal |
| T1 | training | 优化器与超参数 | SPECIFIED | Adam，beta1 = 0.9，beta2 = 0.98，epsilon = 1e-9 | §5.3 — “We used the Adam optimizer [20] with $\beta_{1}=0.9$, $\beta_{2}=0.98$ and $\epsilon=10^{-9}$.” | ✓ 已检出 | — |
| T2 | training | 学习率调度与 warmup | SPECIFIED | lrate = d_model^(-0.5) · min(step_num^(-0.5), step_num · warmup_steps^(-1.5))，warmup_steps = 4000 | §5.3 — “This corresponds to increasing the learning rate linearly for the first” | ✓ 已检出 | — |
| T3 | training | 残差 Dropout 的位置与比率 | SPECIFIED | 对每个子层输出（加到子层输入并归一化之前）做 dropout；对 embedding 与位置编码之和也做 dropout；base 模型 P_drop = 0.1 | §5.4 — “We apply dropout [33] to the output of each sub-layer, before it is added to the sub-layer input and normalized.” | ✓ 已检出 | — |
| T4 | training | 标签平滑 | SPECIFIED | 训练损失使用 label smoothing，eps_ls = 0.1 | §5.4 — “During training, we employed label smoothing of value $\epsilon_{ls}=0.1$” | ✓ 已检出 | — |
| T5 | training | 训练总步数与 batch 规模 | SPECIFIED | base 模型训练 100,000 步；每个 batch 约含 25000 个源 token 与 25000 个目标 token | §5.1 — “Each training batch contained a set of sentence pairs containing approximately 25000 source tokens and 25000 target tokens.” | ✓ 已检出 | — |
| D1 | data | 训练数据集与词表 | SPECIFIED | WMT 2014 English-German（约 4.5M 句对），共享 BPE 词表约 37000 token | §5.1 — “We trained on the standard WMT 2014 English-German dataset consisting of about 4.5 million sentence pairs.” | ✓ 已检出 | — |
| D2 | data | smoke test 使用的数据 | UNSPECIFIED | 最小可运行入口使用随机张量与合成序列（batch=2, seq_len=5, d_model=16），不加载真实数据集 | —（论文未指定） | —（无需引文） | 假设：论文未规定调试/验证用玩具数据；最小入口只需验证核心路径的形状与数值性质；备选：下载小型公开翻译数据集（如 multi30k）做端到端检查 |
| E1 | evaluation | 论文报告的主结果 | SPECIFIED | 论文报告 WMT 2014 En-De 28.4 BLEU（base/big 模型）；本工具不复现完整 BLEU，仅在 checks.json 记录结构性数值核对，并将 BLEU 标为 not_run | §abstract — “Our model achieves 28.4 BLEU on the WMT 2014 English-to-German translation task, improving over the existing best results, including ensembles, by over 2 BLEU.” | ✓ 已检出 | — |
| E2 | evaluation | BLEU 指标计算细节 | UNSPECIFIED | 不实现 BLEU 计算；若需复现建议使用 sacrebleu 的 WMT14 配置 | —（论文未指定） | —（无需引文） | 假设：论文未说明 BLEU 的 tokenizer、平滑方式与实现库，不同实现结果不同；备选：sacrebleu；nltk.translate.bleu_score |

## 3. 未指定与部分指定项汇总

这些条目在论文中没有完整规定，实现采用了默认选择或推断；它们是最需要人工复核或对照官方代码的部分。

| # | 类别 | 审计项 | 状态 | 我们的选择 | 假设依据 | 备选方案 |
|---|---|---|---|---|---|---|
| A5 | architecture | LayerNorm epsilon | UNSPECIFIED | LayerNorm 中 eps = 1e-6 | 论文给出了 Post-LN 结构（LayerNorm(x + Sublayer(x))），但未说明 epsilon，取常见默认值 1e-6 | 1e-5（PyTorch 默认）；1e-8 |
| A6 | architecture | 多头注意力的张量拆分实现 | PARTIALLY_SPECIFIED | 把 d_model 线性投影到 h×d_k 后 reshape/transpose 成 h 个头并行计算，再拼接后投影 W^O | 论文只给出 MultiHead 的数学定义与投影矩阵形状，未规定具体张量拆分/拼接写法；采用与公式等价的标准 reshape+transpose 实现 | 为每个头单独定义线性层再拼接 |
| A7 | architecture | 参数初始化方案 | UNSPECIFIED | 玩具 numpy 实现采用 N(0, 1/sqrt(d_in)) 缩放随机初始化；PyTorch 版本可用 Xavier uniform | 论文未说明线性层与 embedding 的初始化细节，采用常见缩放随机初始化 | Xavier uniform（PyTorch nn.Linear 默认）；Kaiming normal |
| D2 | data | smoke test 使用的数据 | UNSPECIFIED | 最小可运行入口使用随机张量与合成序列（batch=2, seq_len=5, d_model=16），不加载真实数据集 | 论文未规定调试/验证用玩具数据；最小入口只需验证核心路径的形状与数值性质 | 下载小型公开翻译数据集（如 multi30k）做端到端检查 |
| E2 | evaluation | BLEU 指标计算细节 | UNSPECIFIED | 不实现 BLEU 计算；若需复现建议使用 sacrebleu 的 WMT14 配置 | 论文未说明 BLEU 的 tokenizer、平滑方式与实现库，不同实现结果不同 | sacrebleu；nltk.translate.bleu_score |

## 4. 引用锚定审计

- 扫描代码/配置文件：6 个；含引用锚点：6 个；覆盖率：**100.0%**（阈值 80%）
- 锚点总数：81（章节 73 · 公式 8 · 表格 0 · 图 0 · 算法 0 · 附录 0 · arXiv 0）
- 不确定性 / 来源标记：`[UNSPECIFIED]` × 13、`[ASSUMPTION]` × 2、`[PARTIALLY_SPECIFIED]` × 1
- 未锚定文件：无
- 悬空章节锚点：无（全部章节引用均存在于论文结构中）
- 锚定检查结论：**通过**

## 5. 运行与数值核对

### 5.1 运行验证

- 命令：`python smoke_test.py`
- 结果：**通过** · 退出码 0 · 耗时 1.099s · 超时上限 120s
- 日志：`logs/verify.log`

输出尾部：

~~~~text
attention out shape: (2, 5, 8)  (batch, seq_q, d_v)
attention weights shape: (2, 5, 5)  max |row_sum - 1| = 2.220e-16
multi-head out shape: (2, 5, 16)  head weights: (2, 2, 5, 5)
ffn out shape: (2, 5, 16)  finite: True
PE(0,0) = 0.0  PE(0,1) = 1.0  PE shape: (5, 16)
encoder layer out shape: (2, 5, 16)
paper head dim check: 512 / 8 = 64  (expected 64)
label smoothing loss (eps_ls=0.1): 1.616987
smoke_test OK
~~~~

### 5.2 数值核对

共 7 项：一致 6 · 不一致 0 · 未运行 1。

| 检查项 | 论文值 | 出处 | 本次运行观测值 | 结论 | 备注 |
|---|---|---|---|---|---|
| Scaled Dot-Product Attention 输出形状 | (batch, seq_q, d_v) | §3.2.1, Eq. 1 | (2, 5, 8) | 一致 ✓ | 玩具维度 batch=2, seq_q=5, d_v=8 |
| 注意力权重按行归一化（softmax） | 权重为 softmax 输出，每行和为 1 | §3.2.1, Eq. 1 | max \|row_sum - 1\| = 2.220e-16 | 一致 ✓ | 数值稳定实现在玩具输入上严格归一 |
| 每头维度 d_k = d_v = d_model / h | 64（d_model=512, h=8） | §3.2.2 | 512 // 8 = 64；玩具维度 16 / 2 = 8 | 一致 ✓ | smoke_test.py 断言 512 // 8 == 64 |
| Sinusoidal 位置编码在 pos=0 的取值 | PE(0,0)=sin(0)=0，PE(0,1)=cos(0)=1 | §3.5 | PE(0,0)=0.0，PE(0,1)=1.0 | 一致 ✓ | 偶数维 sin、奇数维 cos 与论文公式一致 |
| 多头注意力输出形状 | (batch, seq, d_model) | §3.2.2 | (2, 5, 16) | 一致 ✓ | Concat(head_1..head_h) W^O 后恢复 d_model |
| 标签平滑损失（ε_ls = 0.1） | 训练损失使用 eps_ls = 0.1 的标签平滑 | §5.4 | loss = 1.616987（玩具 logits，7 类，batch=2） | 一致 ✓ | 验证损失函数可运行且为有限正值；非论文数值对比 |
| WMT 2014 En-De BLEU 28.4（论文主结果） | 28.4 BLEU | Abstract / §6.1, Table 2 | 未运行（不包含数据集下载、完整训练与 BLEU 评测） | 未运行 — | 最小可运行验证不覆盖完整实验指标 |

## 6. 结论

- 歧义审计：**通过 ✓** — 共 16 项；引文已验证 12 条；四类覆盖：architecture, training, data, evaluation；状态分布 SPECIFIED 11、PARTIALLY_SPECIFIED 1、UNSPECIFIED 4
- 引用锚定：**通过 ✓** — 覆盖率 100.0%，锚点 81 个，悬空锚点 0 处
- 运行验证：**通过 ✓** — `python smoke_test.py`，退出码 0，耗时 1.099s
- 数值核对：**通过 ✓** — 一致 6 项，未运行 1 项

**综合状态：通过（代码与论文的一致性核验、引用锚定与最小可运行验证均通过）**

## 7. 局限与下一步

- 论文正文来自 HTML（LaTeX 风格）转换：公式取自 MathML 的 LaTeX 源码，个别复杂排版（多列公式、跨页表格）可能不完整，关键处请对照原文。
- 有 4 项 UNSPECIFIED：实现采用了报告中记录的默认选择；若论文作者发布了官方代码，建议对照官方实现复核这些选择。
- 数值核对有 1 项标记为 not_run：如条件允许可补跑对应检查。
- 本报告核验的是「实现与论文的一致性」与「最小可运行性」，不代表完整复现论文全部实验指标；数据集下载、完整训练与超参搜索不在本工具保证范围内。
