"""redact：内容级密钥行替换（ING-04 验收门）。

分层：文件名 denylist 在 walker（整文件跳过，单一事实源 SECRET_FILE_RE 复用此处）；
内容命中密钥模式的行在此整行替换为 [REDACTED] 标记后才入 chunk —— 不跳过整个文件。

zero-trust 顺序保证：runner 在任何持久化（project_file 内容元数据 / knowledge_chunk）
之前先做 redact，密钥永不及 DB / embedding / prompt（PITFALLS R4）。
"""
from __future__ import annotations

import re

# 单一事实源：文件名 denylist 与 walker 共用
from app.ingest.walker import SECRET_FILE_RE  # noqa: F401  (re-export)

REDACTED = "[REDACTED]"

CONTENT_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"ghp_[A-Za-z0-9]{36}"),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"xox[baprs]-[A-Za-z0-9-]+"),
    re.compile(r"(?i)(api[_-]?key|token|password|secret)\s*[=:]\s*['\"][^'\"]{8,}['\"]"),
]


def redact_content(text: str) -> tuple[str, int]:
    """命中行整行替换为 [REDACTED] 行，返回 (新文本, 命中行数)；不跳过整个文件。

    逐行判定（行粒度即「命中行」定义）：任一 pattern 命中即整行替换。
    """
    out_lines: list[str] = []
    hits = 0
    for line in text.split("\n"):
        if any(p.search(line) for p in CONTENT_PATTERNS):
            out_lines.append(REDACTED)
            hits += 1
        else:
            out_lines.append(line)
    return "\n".join(out_lines), hits
