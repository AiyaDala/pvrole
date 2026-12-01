"""本地知识库加载、清洗与切分。

本模块只读取项目目录中的 .md/.txt 文件，不会自动上传任何资料。
接入云端模型前，请人工确认 knowledge/ 中没有隐私、未公开稿件或密钥。
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path


SUPPORTED_SUFFIXES = {".md", ".txt"}


def _clean_text(text: str) -> str:
    """去除乱码控制符、统一空白；保留中文标点和换行。"""
    text = text.replace("\ufeff", "")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _paragraphs(text: str):
    """按标题或空行优先切分，避免把句子从中间截断。"""
    current_title = "未命名段落"
    buffer = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            if buffer:
                yield current_title, "\n".join(buffer).strip()
                buffer = []
            continue
        heading = re.match(r"^#{1,6}\s+(.+)$", line)
        if heading:
            if buffer:
                yield current_title, "\n".join(buffer).strip()
                buffer = []
            current_title = heading.group(1).strip()
        else:
            buffer.append(line)
    if buffer:
        yield current_title, "\n".join(buffer).strip()


def _split_piece(title: str, text: str, chunk_size: int, overlap: int):
    """对过长段落做长度兜底切分，并保留少量重叠内容。"""
    if len(text) <= chunk_size:
        yield title, text
        return
    start = 0
    while start < len(text):
        end = min(start + chunk_size, len(text))
        yield title, text[start:end]
        if end == len(text):
            break
        start = max(end - overlap, start + 1)


def load_knowledge_chunks(
    knowledge_dir: Path,
    *,
    chunk_size: int = 800,
    overlap: int = 120,
) -> list[dict]:
    """读取知识库并返回带来源元数据的片段列表。

    参数保持为普通 Python 类型，方便后续替换为向量数据库而不改变上层接口。
    """
    knowledge_dir = Path(knowledge_dir)
    if not knowledge_dir.exists():
        return []

    chunks = []
    seen_hashes = set()
    for path in sorted(knowledge_dir.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in SUPPORTED_SUFFIXES:
            continue
        # README 仅是目录使用说明，不作为业务知识参与检索，避免说明文字污染结果。
        if path.name.lower() == "readme.md":
            continue
        text = _clean_text(path.read_text(encoding="utf-8"))
        if not text:
            continue
        relative = path.relative_to(knowledge_dir).as_posix()
        for title, paragraph in _paragraphs(text):
            for piece_title, piece in _split_piece(title, paragraph, chunk_size, overlap):
                digest = hashlib.sha256(piece.encode("utf-8")).hexdigest()
                if digest in seen_hashes:
                    continue
                seen_hashes.add(digest)
                chunks.append(
                    {
                        "source_id": f"S{len(chunks) + 1}",
                        "source_file": relative,
                        "title": piece_title,
                        "chunk_index": len(chunks),
                        "text": piece,
                    }
                )
    return chunks

