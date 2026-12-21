"""数据管道骨架（不自动下载数据集）。

# §5.1 — "We trained on the standard WMT 2014 English-German dataset consisting of about 4.5 million sentence pairs."
# §5.1 — "Sentences were encoded using byte-pair encoding [3], which has a shared source-target vocabulary of about 37000 tokens."
# §5.1 — "Sentence pairs were batched together by approximate sequence length."

使用前请自行下载 WMT 2014 English-German 数据集并准备共享 BPE 词表；
本文件只给出 Dataset 骨架与张量形状约定，最小可运行验证（smoke_test.py）不依赖它。
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class Batch:
    """一个训练 batch 的张量约定。

    src_tokens: (batch, src_len) int64 — 源语言 token id
    tgt_input:  (batch, tgt_len) int64 — 目标语言输入（右移一位）
    tgt_output: (batch, tgt_len) int64 — 目标语言标签
    """

    src_tokens: np.ndarray
    tgt_input: np.ndarray
    tgt_output: np.ndarray


class WMT2014Dataset:
    """WMT 2014 En-De 数据集骨架（# §5.1）。

    TODO(数据获取):
      1. 下载 WMT 2014 English-German 训练/验证/测试集（newstest2013 / newstest2014）；
      2. 训练共享 BPE 词表（约 37000 token，§5.1）；
      3. 将句子编码为 token id，并按近似序列长度分批（§5.1）。
    """

    def __init__(self, data_dir: str, vocab_size: int = 37000, max_len: int = 128):
        self.data_dir = data_dir
        self.vocab_size = vocab_size  # §5.1 — 共享 BPE 词表约 37000 token
        self.max_len = max_len  # [UNSPECIFIED] 论文未给出截断长度，常见取 128

    def __len__(self) -> int:
        # TODO: 返回句对数量（论文：约 4.5M 句对，§5.1）
        raise NotImplementedError("请先按 docstring 中的 TODO 准备数据")

    def __getitem__(self, index: int) -> Batch:
        # TODO: 读取第 index 个句对，编码并截断/填充到统一长度
        raise NotImplementedError("请先按 docstring 中的 TODO 准备数据")
