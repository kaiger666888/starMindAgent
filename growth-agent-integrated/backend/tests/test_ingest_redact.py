"""redact 测试：内容级密钥行替换 + 文件名 denylist 单一事实源（ING-04）。"""
from __future__ import annotations

from app.ingest.redact import REDACTED, redact_content
from app.ingest.walker import SECRET_FILE_RE


async def test_leaked_fixture_redacted(mini_repo_zip_bytes):
    """leaked.py 经 redact：含 [REDACTED]、不含 sk-fake 段、正常行保留、计数正确。"""
    from app.ingest.walker import walk_zip

    entries, _ = walk_zip(mini_repo_zip_bytes)
    leaked = next(e for e in entries if e.rel_path == "src/core/leaked.py")
    redacted, hits = redact_content(leaked.content)

    assert hits == 1
    assert REDACTED in redacted
    assert "sk-fake123456789012345678" not in redacted
    assert "sk-fake" not in redacted
    # 正常行原样保留
    assert "def public_lookup" in redacted
    assert '"plan": "free"' in redacted


async def test_redact_various_patterns():
    """各 CONTENT_PATTERNS 逐类命中。"""
    cases = [
        ('-----BEGIN RSA PRIVATE KEY-----\nabc', 1),
        ('aws_key = "AKIAIOSFODNN7EXAMPLE"', 1),      # AKIA + 16 位
        ('token = "ghp_' + "a" * 36 + '"', 1),        # ghp_ 与引号赋值同命中一行 → 整行计 1
        ('xoxb-123456-abcdef', 1),
    ]
    for text, expected in cases:
        out, hits = redact_content(text)
        assert hits == expected, (text, hits)
        assert REDACTED in out


async def test_redact_private_key_multiline_block():
    """PEM 头行命中即整行替换；块内后续行不含敏感语义时保留（行粒度）。"""
    pem = "line1\n-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAA\nline3"
    out, hits = redact_content(pem)
    assert hits == 1
    lines = out.split("\n")
    assert lines[1] == REDACTED
    assert lines[0] == "line1" and lines[3] == "line3"


async def test_redact_no_false_positives():
    """正常代码不误伤：无引号赋值 / 短值 / 普通词。"""
    ok_code = (
        "token = get_token(user)\n"
        'password = "1234"\n'
        "self.secret_value = compute()\n"
        "apikeys = ['a', 'b']\n"
        "x = 1\n"
    )
    out, hits = redact_content(ok_code)
    assert hits == 0
    assert out == ok_code


def test_filename_denylist_single_source():
    """SECRET_FILE_RE：walker/redact 单一事实源；命中/不命中边界。"""
    hits = [".env", ".env.local", "config/.env", "server.pem", "client.key",
            "id_rsa", "id_rsa.pub", "credentials.json", "my-secret.txt",
            "cert.p12", "app.keystore", ".npmrc", ".netrc"]
    for p in hits:
        assert SECRET_FILE_RE.search(p), p

    safe = ["src/core/engine.py", "README.md", "docs/guide.md", "package.json",
            "environments.py", "sustainable.md", "monitorenv.txt"]
    for p in safe:
        assert not SECRET_FILE_RE.search(p), p
