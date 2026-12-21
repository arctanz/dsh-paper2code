"""标签平滑交叉熵（§5.4）。

# §5.4 — "During training, we employed label smoothing of value eps_ls=0.1"
# §3.4 — 输出经线性变换与 softmax 得到下一 token 概率
"""

from __future__ import annotations

import numpy as np


def log_softmax(logits: np.ndarray, axis: int = -1) -> np.ndarray:
    """数值稳定的 log-softmax（[ASSUMPTION] 论文未规定实现细节）。"""
    shifted = logits - np.max(logits, axis=axis, keepdims=True)
    return shifted - np.log(np.sum(np.exp(shifted), axis=axis, keepdims=True))


def label_smoothing_loss(
    logits: np.ndarray, targets: np.ndarray, num_classes: int, eps_ls: float = 0.1
) -> float:
    """§5.4 — 标签平滑交叉熵损失。

    "During training, we employed label smoothing of value eps_ls = 0.1"（§5.4）

    形状：
      logits:  (batch, num_classes) — 未归一化的预测分数
      targets: (batch,)             — 正确类别索引
    返回：标量平均损失
    """
    batch = logits.shape[0]  # (batch,)
    log_probs = log_softmax(logits, axis=-1)  # (batch, num_classes)
    smooth = np.full((batch, num_classes), eps_ls / num_classes, dtype=np.float64)  # (batch, num_classes)
    smooth[np.arange(batch), targets] += 1.0 - eps_ls
    loss = -np.sum(smooth * log_probs, axis=-1)  # (batch,)
    return float(np.mean(loss))
