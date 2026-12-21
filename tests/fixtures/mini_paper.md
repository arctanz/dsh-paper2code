# Tiny Adaptive Optimizer: A Toy Paper

- arXiv: https://arxiv.org/abs/2401.00001
- Authors: Ada Lovelace, Alan Turing
- Published: 2024-01-01

---

## Abstract

We introduce the Tiny Adaptive Optimizer (TAO), a first-order optimization method for stochastic objectives. TAO maintains an exponential moving average of gradients and scales each coordinate by the square root of a running second moment.

## 1 Introduction

First-order optimization is central to machine learning. Our code is available at https://github.com/example/tiny-adaptive-optimizer for reproducibility.

## 2 Method

### 2.1 Update Rule

Let g_t be the gradient at step t. We compute the first moment as m_t = beta1 * m_{t-1} + (1 - beta1) * g_t.

The second moment is maintained in the same way with beta2 = 0.999. We use a default learning rate of alpha = 0.001 and epsilon = 1e-8 in all experiments.

$$ m_t = \beta_1 m_{t-1} + (1 - \beta_1) g_t $$ (1)

$$ v_t = \beta_2 v_{t-1} + (1 - \beta_2) g_t^2 $$ (2)

The update direction is given by Eq. 2 combined with the first moment.

Algorithm 1: TAO update for one parameter tensor.
Require: learning rate alpha, decay rates beta1 and beta2
1: g <- gradient of loss
2: m <- beta1 * m + (1 - beta1) * g
3: v <- beta2 * v + (1 - beta2) * g * g
4: return alpha * m / (sqrt(v) + epsilon)

## 3 Experiments

Table 1: Default hyperparameters used in our experiments.

| Name | Value |
|---|---|
| alpha | 0.001 |
| beta1 | 0.9 |
| beta2 | 0.999 |
| epsilon | 1e-8 |

Figure 1: Loss curves on the toy quadratic objective.

We evaluate on a synthetic quadratic objective and report the loss in Table 1. All models are trained on a single CPU core.

## 4 Conclusion

TAO is simple and effective for the toy objective.

## References

[1] Some reference about optimization.
