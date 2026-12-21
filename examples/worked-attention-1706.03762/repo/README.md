# Attention Is All You Need —— 最小复现实现

- 论文：*Attention Is All You Need*（Vaswani et al., 2017）
- arXiv：https://arxiv.org/abs/1706.03762
- 复现范围：见 [`../contribution.md`](../contribution.md) 与 [`REPRODUCTION_NOTES.md`](REPRODUCTION_NOTES.md)

## 实现内容

| 组件 | 论文位置 | 代码 |
|---|---|---|
| Scaled Dot-Product Attention | §3.2.1, Eq. 1 | `src/model.py: scaled_dot_product_attention` |
| Multi-Head Attention | §3.2.2 | `src/model.py: multi_head_attention` |
| Position-wise Feed-Forward Network | §3.3, Eq. 2 | `src/model.py: positionwise_feed_forward` |
| Sinusoidal Positional Encoding | §3.5 | `src/model.py: sinusoidal_positional_encoding` |
| Encoder Layer（Post-LN） | §3.1 | `src/model.py: EncoderLayer` |
| Label Smoothing 损失 | §5.4 | `src/loss.py: label_smoothing_loss` |
| 数据管道骨架（WMT 2014 + BPE） | §5.1 | `src/data.py: WMT2014Dataset` |

## 快速开始

```bash
pip install -r requirements.txt
python smoke_test.py
```

`smoke_test.py` 在 CPU 上用 numpy 以玩具维度（batch=2, seq=5, d_model=16, h=2）验证核心前向路径，
并打印可核对的数值（输出形状、注意力权重归一化误差、位置编码取值、头维度 512/8=64、标签平滑损失）。

## 文件结构

```
configs/base.yaml      论文超参数（每项注明 § 出处或 [UNSPECIFIED]）
src/model.py           注意力 / 多头注意力 / FFN / 位置编码 / EncoderLayer
src/loss.py            标签平滑交叉熵（§5.4）
src/data.py            WMT 2014 En-De Dataset 骨架（不自动下载）
smoke_test.py          最小可运行验证入口
REPRODUCTION_NOTES.md  歧义审计摘要、未指定选择与已知偏差
```

## 未实现（明确不在最小范围内）

- 完整 Encoder/Decoder 堆叠、掩码解码器与跨注意力（仅提供 EncoderLayer 作为示例）
- WMT 2014 数据下载、BPE 词表训练、完整训练（Adam + warmup 调度超参数已记录在 `configs/base.yaml`）
- BLEU 评测（论文报告 WMT 2014 En-De 28.4 BLEU，本实现未复现该指标）

## 引用

```bibtex
@inproceedings{vaswani2017attention,
  title={Attention is all you need},
  author={Vaswani, Ashish and Shazeer, Noam and Parmar, Niki and Uszkoreit, Jakob and Jones, Llion and Gomez, Aidan N and Kaiser, {\L}ukasz and Polosukhin, Illia},
  booktitle={Advances in Neural Information Processing Systems},
  volume={30},
  year={2017}
}
```
