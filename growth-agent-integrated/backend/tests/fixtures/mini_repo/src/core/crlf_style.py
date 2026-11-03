# crlf_style：CRLF 行尾的 Windows 风格模块（测试夹具，假数据）。
# walker 断言：入库文本行尾统一为 LF，content 中不出现回车符。

def windows_only(name: str) -> str:
    # 把名字包上方括号（占位逻辑）
    return f"[{name}]"
