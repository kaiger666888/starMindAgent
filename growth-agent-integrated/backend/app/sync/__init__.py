"""学习数据推送：每日定时快照备份 + 可选 webhook 日报通知。

组成：
- snapshot  全量学习数据 JSON 快照（build + 滚动落盘）
- digest    当日学习统计 + 中文日报文本
- webhook   日报 POST 到外部 IM（generic/feishu/dingtalk 三种 payload）
- worker    每日 PUSH_TIME 触发的进程内 PushWorker + run_push 编排
"""
