# 参考 01：歧义审计清单与 audit.json 规范

> 改编自 PrathamLearnsToCode/paper2code（MIT）的 `pipeline/03_ambiguity_audit.md`，并结合本插件的确定性校验（`paper2code_audit_check`）做了精简与改写。

## 为什么先做审计

论文是“写给读者理解的”，不是“写给机器执行的”。关键超参数常藏在附录、脚注和表格标题里，甚至完全没写。
如果直接写代码，模型会不自觉地补全空白，最后你分不清哪些来自论文、哪些是模型自己编的。
审计的目标：**每一个实现选择，都能说清它是论文明确的、部分明确的，还是我们自己定的。**

## 字段规范

`audit.json` 是一个列表，或形如 `{"items": [...]}` 的对象。每个条目：

| 字段 | 必填 | 说明 |
|---|---|---|
| `id` | 建议 | 短标识，如 `A1`、`T2`、`D1`、`E1`（缺省自动编号 `A01`…） |
| `category` | 是 | `architecture` / `training` / `data` / `evaluation`（可另加 `other`）；**四类每类至少 1 条** |
| `item` | 建议 | 被审计的实现细节名称，如 `"LayerNorm epsilon"` |
| `status` | 是 | `SPECIFIED` / `PARTIALLY_SPECIFIED` / `UNSPECIFIED` |
| `decision` | 是 | 我们采用的实现选择 / 默认值（非空） |
| `evidence.section` | 建议 | 引文所在章节编号，如 `"3.1"`、`"A"`、`"abstract"`；与引文实际位置不一致会被告警 |
| `evidence.quote` | 视状态 | `SPECIFIED` / `PARTIALLY_SPECIFIED` 必填；从 `paper.md` 逐字复制的连续英文片段 |
| `evidence.source` / `evidence.url` | 可选 | 依据是官方代码时写 `"official_code"` + 仓库文件链接，替代 quote |
| `assumption` | 建议 | `PARTIALLY_SPECIFIED` / `UNSPECIFIED` 时说明歧义点与推断依据 |
| `alternatives` | 建议 | `UNSPECIFIED` 时列出至少 1 个常见备选方案（字符串数组） |

### 三种状态

- **SPECIFIED**：论文明确写了。给出原句 + 章节。例：`"we use Adam with β1 = 0.9"`。
- **PARTIALLY_SPECIFIED**：论文提到了但不完整/含糊。给出原句 + 说明歧义点 + 你的推断。例：论文说 “with dropout”，但没说加在哪。
- **UNSPECIFIED**：论文完全没提。**不要给引文**；写清你采用的默认值、依据、备选方案。

### 引文怎么写才能通过核验

- 从 `paper.md` 或 `sections/*.md` **复制**整句或从句，不要改写、不要翻译、不要拼接两处。
- 长度至少 15 个字符（校验要求有效字符 ≥ 12）。
- 不要包含 `$...$` 行内公式、表格竖线或跨行断词；优先选正文中的普通英文句子。
- `evidence.section` 写引文实际所在的章节编号。只写父章节（如引文在 §3.2.1，写 `§3.2`）可以通过；
  但写错章节（如引文在 §3.1，写成 `§4.2`）会触发 `section_mismatch` 告警。
- 找不到可逐字引用的原句，就说明它其实是 `UNSPECIFIED` 或 `PARTIALLY_SPECIFIED`，而不是硬编一句。

## 检查清单（逐项搜索：方法 → 实验/实现细节 → 附录 → 脚注 → 图表标题）

### architecture（架构/算法主体）

| 检查项 | 找什么 | 常藏在哪里 |
|---|---|---|
| 层数 / 深度 | “N layers”, “L = 6” | 实验设置、Table |
| 隐藏维度 | d_model / hidden size | 架构图标题、附录配置表 |
| 注意力头数 / 每头维度 | h = 8；d_k 常为 d_model / h 但不总是 | 架构小节、附录 |
| 前馈中间维度 | d_ff、扩张倍数 | 附录、模型细节 |
| 激活函数 | ReLU / GELU / SiLU / tanh | 常未写，**不要默认 ReLU** |
| 归一化类型与位置 | LayerNorm / BatchNorm / RMSNorm；Pre-LN 还是 Post-LN | 正文 vs 图可能矛盾 |
| 归一化 epsilon | 1e-5 / 1e-6 / 1e-8 | 几乎不写 |
| 初始化方案 | Xavier / Kaiming / 自定义 | 附录，或完全没写 |
| dropout 比率与位置 | 注意力后？FFN 后？embedding？ | 附录；位置常含糊 |
| 残差连接、偏置项、权重共享 | bias 有无；embedding 与输出投影是否共享 | 常不写 |
| 词表大小 / 最大序列长度 / 输入尺寸 | 数据处理与实验设置 | 数据小节、附录 |

### training（训练）

| 检查项 | 找什么 | 常藏在哪里 |
|---|---|---|
| 优化器 | Adam / AdamW / SGD / L-BFGS | 实验设置 |
| 学习率（峰值/基础） | lr | 实验设置、附录 |
| Adam betas / eps | β1, β2, ε | 附录；常只写 “Adam” |
| 权重衰减 | 值，以及是否作用于 bias/LayerNorm | 附录 |
| 学习率调度 | warmup 类型、衰减方式、warmup 步数 | 附录；常只写 “linear warmup” |
| 总步数 / epoch 数 / batch size | 区分全局与单卡 | 实验设置 |
| 梯度裁剪 / 混合精度 / 梯度累积 | max norm、fp16/bf16 | 附录 |
| 随机种子、硬件、EMA | seed、GPU 数、EMA 衰减率 | 附录；扩散模型常看 EMA |

### data（数据）

| 检查项 | 找什么 |
|---|---|
| 数据集名称与版本 | 精确标识（如 CIFAR-10、WMT 2014 En-De） |
| 预处理 | 分词器、归一化、缩放、截断 |
| 数据增强 | 随机裁剪、翻转、mixup 等 |
| 划分 | 训练/验证/测试划分与大小 |
| 输入维度 / 序列长度 | 模型实际接收的尺寸 |

### evaluation（评估）

| 检查项 | 找什么 |
|---|---|
| 指标 | accuracy、BLEU、FID、perplexity 等 |
| 指标计算细节 | 哪个 BLEU 实现、是否平滑、tokenizer 是否一致 |
| 评估频率与推理设置 | 多久评一次、beam size、是否 TTA |
| 论文报告的主结果数字 | 记录 Table 中的关键数值，可写入后续 `checks.json` 对照 |

## 搜索技巧

1. 在 `paper.md` 里搜索术语：`learning rate`、`dropout`、`optimizer`、`batch size`、`initialization`、`epoch`、`appendix`、`implementation details`。
2. 附录（`sections/` 里 `kind=appendix` 的文件）与表格标题是超参数的常见藏身处。
3. 看到 “following [X]” / “similar to [X]” / “standard settings”：记下参考文献，说明 X 规定了什么，并考虑标为 `PARTIALLY_SPECIFIED`。
4. 官方代码只能帮助**解决**歧义（标 `[FROM_OFFICIAL_CODE]`），不能替代论文原文；官方代码与论文冲突时以论文为准并注明差异。

## 自检（写完 audit.json 后）

- [ ] 四类（architecture / training / data / evaluation）每类至少 1 条
- [ ] 每个 `SPECIFIED` / `PARTIALLY_SPECIFIED` 都有能逐字在 `paper.md` 中检出的 `quote`
- [ ] 每个 `UNSPECIFIED` 都有默认选择与至少 1 个备选
- [ ] 查过附录与表格标题，而不是只看方法正文
- [ ] `evidence.section` 与引文实际位置一致
- [ ] 没有把模型自己的选择写成 `SPECIFIED`
