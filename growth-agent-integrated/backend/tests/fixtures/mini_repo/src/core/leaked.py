"""泄漏样例：内容级 redact 的验证目标（假密钥，非真实凭据）。"""

API_KEY = "sk-fake123456789012345678"


def public_lookup(user_id: str) -> dict:
    """正常业务函数：redact 后必须原样保留。"""
    return {"user_id": user_id, "plan": "free"}
