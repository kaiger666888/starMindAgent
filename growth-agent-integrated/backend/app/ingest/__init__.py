"""工程摄取管线（Phase 2，零 LLM）。

子模块：
- walker:   zip/本地目录安全遍历、过滤、解码、路径归一化、sha1
- chunker:  AST 感知分块（tree-sitter）+ 行级/md 降级
- redact:   内容级密钥行替换（文件名 denylist 在 walker）
- jobs:     code_project/project_file/knowledge_chunk 持久化作业状态
- runner:   IngestRunner 单例（阶段机 / 协作取消 / sha1 续传 / 孤儿回收）

全程零推理调用：本包不 import app.inference（MH-4，runtime 计数炸弹断言）。
"""
