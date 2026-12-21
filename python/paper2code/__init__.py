"""paper2code 核心流水线（仅依赖 Python 标准库，pypdf 为可选依赖）。

子模块：
  fetch     抓取并解析论文（arXiv / 本地文件）
  structure 章节、公式、表格、图、算法结构抽取
  audit     歧义审计 audit.json 校验与引文核验
  anchors   生成代码的引用锚定扫描
  verify    带超时与日志的运行验证
  report    确定性中文复现报告生成
"""

__version__ = "0.1.0"
