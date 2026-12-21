"""最小可运行验证：Attention Is All You Need（CPU / numpy 玩具规模）。

锚点：
  §3.2.1, Eq. 1 — Scaled Dot-Product Attention
  §3.2.2        — Multi-Head Attention（h=8, d_k = d_v = d_model / h = 64）
  §3.3, Eq. 2   — Position-wise Feed-Forward Network
  §3.5          — Sinusoidal Positional Encoding
  §5.4          — Label Smoothing（eps_ls = 0.1）

运行：在 repo/ 目录下执行 `python smoke_test.py`（仅依赖 numpy，几秒内完成）。
"""

from __future__ import annotations

import numpy as np

from src.loss import label_smoothing_loss
from src.model import (
    EncoderLayer,
    multi_head_attention,
    positionwise_feed_forward,
    scaled_dot_product_attention,
    softmax,
    sinusoidal_positional_encoding,
)


def main() -> None:
    rng = np.random.default_rng(0)
    # 玩具维度（# [UNSPECIFIED] 非论文数值；论文 base 配置见 configs/base.yaml）
    batch, seq_q, seq_k = 2, 5, 5
    d_model, n_heads, d_ff = 16, 2, 32
    d_k = d_v = d_model // n_heads  # §3.2.2 — d_k = d_v = d_model / h
    assert 512 // 8 == 64  # §3.2.2 — 论文配置：d_model=512, h=8 → d_k = d_v = 64

    # --- §3.2.1, Eq. 1 — Scaled Dot-Product Attention ---
    q = rng.normal(size=(batch, seq_q, d_k))
    k = rng.normal(size=(batch, seq_k, d_k))
    v = rng.normal(size=(batch, seq_k, d_v))
    attn_out, weights = scaled_dot_product_attention(q, k, v)
    assert attn_out.shape == (batch, seq_q, d_v)
    assert weights.shape == (batch, seq_q, seq_k)
    row_sum_err = float(np.max(np.abs(weights.sum(axis=-1) - 1.0)))

    # --- §3.2.2 — Multi-Head Attention ---
    x = rng.normal(size=(batch, seq_q, d_model))
    wq = rng.normal(0.0, 1.0 / np.sqrt(d_model), size=(d_model, d_model))
    wk = rng.normal(0.0, 1.0 / np.sqrt(d_model), size=(d_model, d_model))
    wv = rng.normal(0.0, 1.0 / np.sqrt(d_model), size=(d_model, d_model))
    wo = rng.normal(0.0, 1.0 / np.sqrt(d_model), size=(d_model, d_model))
    mha_out, head_weights = multi_head_attention(x, wq, wk, wv, wo, n_heads)
    assert mha_out.shape == (batch, seq_q, d_model)
    assert head_weights.shape == (batch, n_heads, seq_q, seq_k)

    # --- §3.3, Eq. 2 — Position-wise Feed-Forward Network ---
    w1 = rng.normal(0.0, 0.1, size=(d_model, d_ff))
    b1 = np.zeros(d_ff)
    w2 = rng.normal(0.0, 0.1, size=(d_ff, d_model))
    b2 = np.zeros(d_model)
    ff_out = positionwise_feed_forward(x, w1, b1, w2, b2)
    assert ff_out.shape == (batch, seq_q, d_model)
    assert np.all(np.isfinite(ff_out))

    # --- §3.5 — Sinusoidal Positional Encoding ---
    pe = sinusoidal_positional_encoding(seq_q, d_model)
    assert pe.shape == (seq_q, d_model)
    assert np.allclose(pe[0, 0], 0.0)  # sin(0) = 0
    assert np.allclose(pe[0, 1], 1.0)  # cos(0) = 1
    assert float(np.max(np.abs(pe))) <= 1.0 + 1e-12

    # --- §3.1 — Encoder Layer（Post-LN：LayerNorm(x + Sublayer(x))）---
    layer = EncoderLayer(d_model=d_model, n_heads=n_heads, d_ff=d_ff, dropout=0.1, seed=1)
    layer_out, _ = layer(x + pe[None, :, :])  # 加入位置编码后再过编码器层
    assert layer_out.shape == (batch, seq_q, d_model)
    assert np.all(np.isfinite(layer_out))

    # --- §5.4 — Label Smoothing（eps_ls = 0.1）---
    logits = rng.normal(size=(batch, 7))
    targets = np.array([1, 4])
    loss = label_smoothing_loss(logits, targets, num_classes=7, eps_ls=0.1)
    assert np.isfinite(loss) and loss > 0

    print(f"attention out shape: {tuple(attn_out.shape)}  (batch, seq_q, d_v)")
    print(f"attention weights shape: {tuple(weights.shape)}  max |row_sum - 1| = {row_sum_err:.3e}")
    print(f"multi-head out shape: {tuple(mha_out.shape)}  head weights: {tuple(head_weights.shape)}")
    print(f"ffn out shape: {tuple(ff_out.shape)}  finite: {bool(np.all(np.isfinite(ff_out)))}")
    print(f"PE(0,0) = {pe[0, 0]:.1f}  PE(0,1) = {pe[0, 1]:.1f}  PE shape: {tuple(pe.shape)}")
    print(f"encoder layer out shape: {tuple(layer_out.shape)}")
    print(f"paper head dim check: 512 / 8 = {512 // 8}  (expected 64)")
    print(f"label smoothing loss (eps_ls=0.1): {loss:.6f}")
    print("smoke_test OK")


if __name__ == "__main__":
    main()
