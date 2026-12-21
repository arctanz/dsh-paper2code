# 参考 02：代码生成、引用锚定与最小可运行入口规范

> 改编自 PrathamLearnsToCode/paper2code（MIT）的 `pipeline/04_code_generation.md`、`scaffolds/*`，并结合本插件的 `paper2code_anchor_check` / `paper2code_verify` 做了精简与改写。

## 目标

生成的代码要像“读了论文三遍、认真实现的人”写的：
每一处实现选择要么锚定到论文（`§` / `Eq.` / `Table` / `Figure` / `Algorithm` / `Appendix`），
要么诚实标注 `[UNSPECIFIED]`。代码在 CPU 玩具规模下可运行，并能打印可核对的数值。

## 生成顺序（依赖自上而下）

1. `configs/base.yaml` — 先落所有超参数，代码只读配置
2. `src/utils.py` — 多处复用的工具（掩码、位置编码等）
3. `src/model.py` — 架构/算法主体
4. `src/loss.py` — 损失函数
5. `src/data.py` — Dataset 骨架与数据获取说明
6. `src/train.py` — 训练/优化步骤
7. `src/evaluate.py` — 指标计算
8. `requirements.txt` — 真正用到的依赖
9. `REPRODUCTION_NOTES.md` — 由 `audit.json` 整理的人读说明
10. `README.md` — 论文信息、实现范围、运行方法
11. `smoke_test.py`（或 `src/demo.py`）— 最小可运行入口（CPU、玩具规模）

## 引用锚定（强制）

每个类、非平凡函数、关键实现选择都要有锚点注释：

```python
# §3.2 — "We apply layer normalization before each sub-layer"（Pre-LN）
# §3.2, Eq. 2 — attention_weights = softmax(QK^T / sqrt(d_k))
# §4.1, Table 2 — d_model = 512, h = 8, d_ff = 2048
# Eq. (4) — 对应论文公式 (4) 的损失
# Algorithm 1 — 按伪代码步骤 3–7 更新一阶/二阶矩
# Appendix A — 超参数搜索范围
```

不确定性标记：

```python
# [UNSPECIFIED] 论文未给出 LayerNorm epsilon，取 1e-6（常见默认）
# Alternatives: 1e-5（PyTorch 默认）, 1e-8
self.norm = nn.LayerNorm(d_model, eps=1e-6)

# [PARTIALLY_SPECIFIED] "We use dropout for regularization" (§3.3)
# 论文未说明加在哪里；按常见实现放在注意力权重与 FFN 输出之后
x = self.dropout(x)

# [ASSUMPTION] 由 "we found pre-norm more stable" (§4.1) 推断使用 Pre-LN
# [FROM_OFFICIAL_CODE] 位置编码实现参考官方仓库 <url>
```

规则：

- `§` / `Sec.` / `Section` 后的章节号必须真实存在于 `paper.json` 的 `structure.sections`（含附录字母，如 `Appendix A`、`§A.1`），否则 `anchor_check` 记为悬空锚点。
- 每个 `.py` / `.ipynb` / `.yaml` 文件至少要有 1 个锚点；目标是全部代码文件都有锚点。
- 标记必须与 `audit.json` 一致：审计里是 `UNSPECIFIED` 的，代码里也要有 `[UNSPECIFIED]`。
- 不要写“见论文”之类无法核对的空泛注释，要写具体 `§` 编号或公式/表格编号。

## 文件规范

### configs/base.yaml

所有超参数集中在此，每个参数注释出处或 `[UNSPECIFIED]`：

```yaml
# Configuration for {paper title}
# Paper: {arxiv_url}
model:
  d_model: 512          # §3.1 — "d_model = 512"
  n_heads: 8            # §3.1 — "h = 8"
  dropout: 0.1          # §4.1 — "P_drop = 0.1"
  norm_eps: 1.0e-6      # [UNSPECIFIED] — LayerNorm epsilon 未说明
training:
  optimizer: "adam"     # §4.1 — "We use the Adam optimizer"
  lr: 0.0001            # [UNSPECIFIED] — 论文只给调度公式的常数项
```

### src/model.py

- 一个概念一个类（Attention / FFN / Block / 整体模型），不要把一切塞进一个巨型类。
- 变量名沿用论文记号（`q`、`k`、`v`、`d_k`），必要时注释 `# 论文记号 h`。
- 配置用 dataclass 或从 yaml 读取；代码里不出现 `512` 这类魔法数字。
- `forward` 的顺序与论文描述顺序一致；每个张量操作写形状注释：
  `# (batch, seq_len, d_model) -> (batch, n_heads, seq_len, d_k)`。
- 不写“顺手”方法（`save/load`、`from_pretrained` 等），除非论文贡献就是它。

### src/loss.py

- 对应论文公式，标 `Eq. (N)`。
- 注明数值稳定处理（log-sum-exp、分母 epsilon 等）。
- 标准损失只在论文有改动处重写，否则包装框架自带实现并注释差异。

### src/data.py

- 只给 Dataset 骨架：说明期望数据格式、预处理步骤、`__getitem__` 返回的张量形状与类型。
- 不自动下载数据集；用 TODO 说明下载/放置位置。路径来自配置，不硬编码。
- 最小入口不要依赖它：用合成玩具数据即可。

### src/train.py

- 贡献是训练方法时，训练循环必须严格按论文算法（对照 Algorithm 框）。
- 贡献是架构时，给最小优化器设置与一步训练示例即可。
- 包含论文指定的优化器超参与学习率调度。

### src/evaluate.py

- 只实现论文主结果表用到的指标函数（输入预测与目标，返回数值），不做完整评测流水线。
- 注明所用指标实现与论文是否一致。

### src/utils.py

- 只放多处复用的工具；只在一个文件用到的工具放回该文件。

### requirements.txt

- 只列真正 import 的包；pin 主版本（如 `torch>=2.0.0`、`numpy>=1.24.0`），并注释用途。
- 若 `smoke_test.py` 仅依赖标准库/numpy，把 torch 写在可选注释里，降低运行门槛。

### REPRODUCTION_NOTES.md 与 README.md

- `REPRODUCTION_NOTES.md`：从 `audit.json` 整理成可读文档：哪些是论文明确的、哪些是部分明确、哪些未指定（默认选择与备选）、与官方代码的差异。
- `README.md`：论文标题/作者/链接、实现范围（对照 `contribution.md`）、文件结构、运行方法（最小入口命令）。

## 最小可运行入口（smoke_test.py）

必须满足：

1. 在 `repo/` 目录下用 `python smoke_test.py` 可直接运行，**CPU、玩具维度**，几秒内结束；
2. 不联网、不下载数据集、不依赖 GPU；数据用随机张量/合成小样本；
3. 覆盖核心贡献的关键路径（如模型前向 + 损失 + 一步反向更新）；
4. 打印 1–3 个可核对的数值（输出形状、损失值、一步更新后参数或损失的变化），并带锚点注释（`# §3.2 — ...`）；
5. 退出码 0 表示通过；内部断言失败时抛出异常（退出码非 0）。

示例结构：

```python
"""最小可运行验证：{论文简称}（CPU 玩具规模）。

# §3.2 — 核心前向路径
# §4.1, Eq. 3 — 优化目标
"""
import numpy as np  # 或 torch

# §3.2, Eq. 2 — 玩具自注意力（形状注释：...）
def toy_attention(x, wq, wk, wv):
    ...

if __name__ == "__main__":
    rng = np.random.default_rng(0)
    ...
    print(f"output shape: {out.shape}")
    print(f"loss before: {loss0:.4f}, after one step: {loss1:.4f}")
    assert loss1 < loss0, "一步更新后损失应下降（玩具二次目标）"
```

## 明确不要生成

- 基线方法或对比实验；分布式训练、checkpoint 管理、实验跟踪、可视化（除非是贡献本身）
- 数据集下载/内嵌；大量单元测试（最小入口即可）；复杂的 CLI 参数解析
- 论文里没有的“改进”或“最佳实践”改动（如把论文的 LayerNorm 换成 RMSNorm）

## 交付前自检

- [ ] 没有魔法数字，超参数都在 `configs/base.yaml` 且有出处或 `[UNSPECIFIED]`
- [ ] 每个类/非平凡函数/关键选择都有 `§` / `Eq.` / `Table` / `Appendix` 等锚点
- [ ] 每个 `[UNSPECIFIED]` 与 `audit.json` 对应
- [ ] 张量操作有形状注释
- [ ] `smoke_test.py` 在 CPU 玩具规模下通过，并打印可核对数值
- [ ] `anchor_check` 通过；`verify` 通过（或已如实记录环境限制）
