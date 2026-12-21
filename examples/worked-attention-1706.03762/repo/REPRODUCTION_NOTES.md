# Reproduction Notes — Attention Is All You Need

本说明由 `../audit.json`（歧义审计）整理而来，完整字段与逐条引文核验见 `../audit.json`、`../audit_check.json` 与 `../REPORT.md`。

## 1. 论文明确规定的实现细节（SPECIFIED）

- Encoder/Decoder 各 6 层；Encoder 层为多头自注意力 + 逐位置前馈，子层输出为 `LayerNorm(x + Sublayer(x))`（§3.1）
- h = 8 个头，d_k = d_v = d_model / h = 64（§3.2.2）
- Scaled Dot-Product Attention：`softmax(Q K^T / sqrt(d_k)) V`（§3.2.1, Eq. 1）
- FFN：两层线性变换 + ReLU，d_model = 512，d_ff = 2048（§3.3, Eq. 2）
- 位置编码：不同频率的正弦/余弦函数（§3.5）
- 优化器 Adam，β1 = 0.9，β2 = 0.98，ε = 1e-9；warmup_steps = 4000，之后按 inverse sqrt 衰减（§5.3）
- 残差 dropout 加在每个子层输出与 embedding+位置编码之和上，P_drop = 0.1（§5.4）
- 标签平滑 ε_ls = 0.1（§5.4）
- 数据：WMT 2014 En-De，约 4.5M 句对，共享 BPE 词表约 37000 token（§5.1）
- 训练：base 模型 100,000 步，每个 batch 约 25000 源 token 与 25000 目标 token（§5.2、§5.1）

## 2. 部分明确（PARTIALLY_SPECIFIED）

- **多头注意力的张量拆分方式**（§3.2.2）：论文只给数学定义与投影矩阵形状，未规定实现写法。
  本实现采用 reshape + transpose 将 d_model 拆成 h 个头，与公式等价。

## 3. 论文未指定（UNSPECIFIED）—— 我们的默认选择

| 项目 | 我们的选择 | 备选 |
|---|---|---|
| LayerNorm epsilon | 1e-6 | 1e-5（PyTorch 默认）、1e-8 |
| 参数初始化 | numpy 玩具实现：N(0, 1/sqrt(d_in)) 缩放随机初始化 | Xavier uniform、Kaiming normal |
| smoke test 数据 | 随机张量 / 合成序列（batch=2, seq=5, d_model=16） | 小型公开数据集（如 multi30k） |
| BLEU 计算细节 | 不实现；复现建议用 sacrebleu WMT14 配置 | sacrebleu、nltk BLEU |

## 4. 已知偏差与未实现内容

- 未实现完整 Encoder/Decoder 堆叠、解码器掩码自注意力与跨注意力；仅提供 `EncoderLayer` 作为核心示例。
- 未下载 WMT 2014 数据，未训练完整模型，因此**未复现论文报告的 BLEU（28.4 / 41.8）**。
- `configs/base.yaml` 中的 `training` 段仅记录论文超参数，`src/` 未实现完整训练循环（最小范围）。
- 玩具实现省略 dropout 的随机丢弃（推理路径），只在配置与代码常量中记录论文比率 0.1。
