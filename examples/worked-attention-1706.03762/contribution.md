# 核心贡献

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
