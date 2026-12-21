"""Attention Is All You Need —— 核心架构组件（numpy 实现）。

论文：https://arxiv.org/abs/1706.03762
本文件实现：
  §3.2.1, Eq. 1 — Scaled Dot-Product Attention
  §3.2.2        — Multi-Head Attention
  §3.3, Eq. 2   — Position-wise Feed-Forward Network
  §3.5          — Sinusoidal Positional Encoding
  §3.1          — Encoder Layer（Post-LN：LayerNorm(x + Sublayer(x))）

说明：为了零依赖在 CPU 上做最小可运行验证，这里用 numpy 实现前向路径；
完整训练（Adam、warmup 调度、WMT 2014 数据）见 configs/base.yaml 的论文超参数。
"""

from __future__ import annotations

import numpy as np


def softmax(x: np.ndarray, axis: int = -1) -> np.ndarray:
    """数值稳定的 softmax。

    # [ASSUMPTION] 论文只写 "apply a softmax function"（§3.2.1），未规定数值实现；
    # 这里减去每行最大值再取指数，避免溢出。
    """
    shifted = x - np.max(x, axis=axis, keepdims=True)
    exp = np.exp(shifted)
    return exp / np.sum(exp, axis=axis, keepdims=True)


def scaled_dot_product_attention(
    q: np.ndarray, k: np.ndarray, v: np.ndarray, mask: np.ndarray | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """§3.2.1, Eq. 1 — Attention(Q, K, V) = softmax(Q K^T / sqrt(d_k)) V。

    形状：
      q: (batch, seq_q, d_k)
      k: (batch, seq_k, d_k)
      v: (batch, seq_k, d_v)
    返回：
      out:     (batch, seq_q, d_v)
      weights: (batch, seq_q, seq_k)
    """
    d_k = q.shape[-1]
    # §3.2.1 — "We compute the dot products of the query with all keys, divide each by sqrt(d_k)"
    scores = q @ np.swapaxes(k, -2, -1) / np.sqrt(d_k)  # (batch, seq_q, seq_k)
    if mask is not None:
        # [UNSPECIFIED] 论文未规定 mask 的填充值；这里用 -1e9（常见实现惯例）
        scores = np.where(mask, scores, -1e9)
    # §3.2.1 — "and apply a softmax function to obtain the weights on the values"
    weights = softmax(scores, axis=-1)  # (batch, seq_q, seq_k)
    out = weights @ v  # (batch, seq_q, d_v)
    return out, weights


def multi_head_attention(
    x: np.ndarray,
    wq: np.ndarray,
    wk: np.ndarray,
    wv: np.ndarray,
    wo: np.ndarray,
    n_heads: int,
) -> tuple[np.ndarray, np.ndarray]:
    """§3.2.2 — MultiHead(Q, K, V) = Concat(head_1, ..., head_h) W^O。

    其中 head_i = Attention(Q W_i^Q, K W_i^K, V W_i^V)（§3.2.2）。
    形状：
      x: (batch, seq, d_model)
      wq/wk/wv: (d_model, d_model)（内部按 n_heads 拆成每头 d_k = d_model / n_heads）
      wo: (d_model, d_model)
    """
    batch, seq, d_model = x.shape
    d_k = wq.shape[1] // n_heads
    d_v = wv.shape[1] // n_heads

    # [PARTIALLY_SPECIFIED] §3.2.2 只给出数学定义与投影矩阵形状，未规定张量拆分写法；
    # 这里采用常见的 reshape + transpose，将 d_model 拆成 h 个头并行计算。
    # §3.2.2 — "linearly project the queries, keys and values h times with different, learned linear projections"
    q = (x @ wq).reshape(batch, seq, n_heads, d_k).transpose(0, 2, 1, 3)  # (batch, h, seq, d_k)
    k = (x @ wk).reshape(batch, seq, n_heads, d_k).transpose(0, 2, 1, 3)  # (batch, h, seq, d_k)
    v = (x @ wv).reshape(batch, seq, n_heads, d_v).transpose(0, 2, 1, 3)  # (batch, h, seq, d_v)

    # §3.2.2 — "we then perform the attention function in parallel, yielding d_v-dimensional output values"
    out, weights = scaled_dot_product_attention(q, k, v)  # out: (batch, h, seq, d_v)
    out = out.transpose(0, 2, 1, 3).reshape(batch, seq, n_heads * d_v)  # (batch, seq, h*d_v)
    # §3.2.2 — "These are concatenated and once again projected, resulting in the final values"
    return out @ wo, weights


def positionwise_feed_forward(
    x: np.ndarray, w1: np.ndarray, b1: np.ndarray, w2: np.ndarray, b2: np.ndarray
) -> np.ndarray:
    """§3.3, Eq. 2 — FFN(x) = max(0, x W_1 + b_1) W_2 + b_2。

    形状：
      x:  (batch, seq, d_model)
      w1: (d_model, d_ff), b1: (d_ff,)
      w2: (d_ff, d_model),  b2: (d_model,)
    返回：(batch, seq, d_model)
    """
    # §3.3 — "two linear transformations with a ReLU activation in between"
    hidden = np.maximum(0.0, x @ w1 + b1)  # (batch, seq, d_ff)
    return hidden @ w2 + b2  # (batch, seq, d_model)


def sinusoidal_positional_encoding(max_len: int, d_model: int) -> np.ndarray:
    """§3.5 — PE(pos, 2i) = sin(pos / 10000^(2i/d_model))，PE(pos, 2i+1) = cos(...)。

    返回：(max_len, d_model)
    """
    pe = np.zeros((max_len, d_model), dtype=np.float64)  # (max_len, d_model)
    pos = np.arange(max_len, dtype=np.float64)[:, None]  # (max_len, 1)
    # §3.5 — "we use sine and cosine functions of different frequencies"
    i_even = np.arange((d_model + 1) // 2, dtype=np.float64)[None, :]  # 偶数维 2i 的 i
    i_odd = np.arange(d_model // 2, dtype=np.float64)[None, :]  # 奇数维 2i+1 的 i
    pe[:, 0::2] = np.sin(pos / np.power(10000.0, (2.0 * i_even) / d_model))  # 偶数维：sin
    if d_model > 1:
        pe[:, 1::2] = np.cos(pos / np.power(10000.0, (2.0 * i_odd) / d_model))  # 奇数维：cos
    return pe


class LayerNorm:
    """§3.1 — LayerNorm(x + Sublayer(x)) 中的层归一化（Post-LN）。

    # [UNSPECIFIED] 论文未给出 epsilon；默认 1e-6（备选：1e-5 PyTorch 默认、1e-8）
    """

    def __init__(self, d_model: int, eps: float = 1e-6):
        self.gamma = np.ones(d_model)  # (d_model,)
        self.beta = np.zeros(d_model)  # (d_model,)
        self.eps = eps

    def __call__(self, x: np.ndarray) -> np.ndarray:
        mean = x.mean(axis=-1, keepdims=True)  # (..., 1)
        var = x.var(axis=-1, keepdims=True)  # (..., 1)
        x_hat = (x - mean) / np.sqrt(var + self.eps)  # (..., d_model)
        return x_hat * self.gamma + self.beta  # (..., d_model)


class EncoderLayer:
    """§3.1 — 编码器层：多头自注意力 + 前馈网络，每个子层后接残差与 LayerNorm。

    "the output of each sub-layer is LayerNorm(x + Sublayer(x))"（§3.1）
    本最小实现只做前向推理，不包含训练；dropout 比率记录为 §5.4 的 P_drop = 0.1。
    """

    def __init__(self, d_model: int, n_heads: int, d_ff: int, dropout: float = 0.1, seed: int = 0):
        # §3.2.2 — "For each of these we use d_k = d_v = d_model / h"（这里要求 d_model 可被 n_heads 整除）
        assert d_model % n_heads == 0, "d_model 必须能被 n_heads 整除"
        rng = np.random.default_rng(seed)
        scale = 1.0 / np.sqrt(d_model)
        # [UNSPECIFIED] 初始化方案：论文未说明；采用 N(0, 1/sqrt(d_in)) 缩放随机初始化
        self.wq = rng.normal(0.0, scale, (d_model, d_model))  # (d_model, d_model)
        self.wk = rng.normal(0.0, scale, (d_model, d_model))
        self.wv = rng.normal(0.0, scale, (d_model, d_model))
        self.wo = rng.normal(0.0, scale, (d_model, d_model))
        self.w1 = rng.normal(0.0, scale, (d_model, d_ff))  # (d_model, d_ff)
        self.b1 = np.zeros(d_ff)
        self.w2 = rng.normal(0.0, 1.0 / np.sqrt(d_ff), (d_ff, d_model))  # (d_ff, d_model)
        self.b2 = np.zeros(d_model)
        self.n_heads = n_heads
        self.dropout = dropout  # §5.4 — "we use a rate of P_drop = 0.1"
        self.norm1 = LayerNorm(d_model)
        self.norm2 = LayerNorm(d_model)

    def __call__(self, x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """编码器层前向：返回 (输出, 注意力权重)。

        # §3.1 — 第一个子层：多头自注意力 + 残差 + LayerNorm
        # §3.1 — 第二个子层：逐位置前馈网络 + 残差 + LayerNorm
        """
        attn_out, weights = multi_head_attention(x, self.wq, self.wk, self.wv, self.wo, self.n_heads)
        x = self.norm1(x + attn_out)  # §3.1 — LayerNorm(x + Sublayer(x))
        ff = positionwise_feed_forward(x, self.w1, self.b1, self.w2, self.b2)
        x = self.norm2(x + ff)  # §3.1 — LayerNorm(x + Sublayer(x))
        return x, weights
