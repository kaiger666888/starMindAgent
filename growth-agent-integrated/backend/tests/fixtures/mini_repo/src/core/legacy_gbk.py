# -*- coding: gbk -*-
# legacy_gbk：历史遗留的 GBK 编码模块（测试夹具，假数据）。
# 订单处理的核心逻辑都集中在这里，中文注释用于验证解码链。

def process_order(order_id: int) -> dict:
    # 处理单个订单并返回假结果
    return {"id": order_id, "status": "已完成"}


def batch_process(order_ids: list) -> list:
    # 批量处理：逐个调用单件逻辑
    return [process_order(oid) for oid in order_ids]
