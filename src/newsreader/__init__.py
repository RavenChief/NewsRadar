"""NewsRadar：新闻采集分析链 + 写作发布链的统一命令行工具。

架构分层（对齐 AI 六层）：
  感知 fetch_rss/fetch_list/merge · 记忆 resources/history ·
  推理 translate/cluster/diff/propose/research/run ·
  工具 core/DeepSeek/images/wechat/publish ·
  输出 daily/distribute · 安全 audit/models/run_state。
"""

__version__ = "2.0.0"
