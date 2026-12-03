"""Talking to the local model through Ollama."""
from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path

DEFAULT_MODEL = "qwen3:8b"
# While you're chatting, background job reading pauses so the one local model answers you first.
# A timestamp file (not a variable) so the separate hourly background check sees it too.
CHAT_FLAG = Path(__file__).resolve().parent.parent / "data" / ".chatting"
CHAT_PAUSE_SEC = 180


def mark_chatting(flag: Path = CHAT_FLAG) -> None:
    try:
        flag.parent.mkdir(parents=True, exist_ok=True)
        flag.touch()
    except OSError:
        pass


def chat_active(flag: Path = CHAT_FLAG, now: float | None = None) -> bool:
    """True if the user sent or got a chat message in the last few minutes."""
    try:
        return (now or time.time()) - flag.stat().st_mtime < CHAT_PAUSE_SEC
    except OSError:
        return False
FAST_MODEL = "llama3.2:3b"


def available_models() -> list[str]:
    """Installed Ollama models, or [] if Ollama isn't running."""
    try:
        import ollama

        # Skip ":cloud" models: Sōsuke promises your data never leaves your computer.
        return sorted(m.model for m in ollama.list().models if not m.model.endswith(":cloud"))
    except Exception:
        return []


def stream_chat(messages: list[dict], model: str = DEFAULT_MODEL) -> Iterator[str]:
    """Yield reply text chunks. qwen3's <think> blocks are dropped via think=False."""
    import ollama

    kwargs = {"think": False} if model.startswith("qwen3") else {}
    for chunk in ollama.chat(model=model, messages=messages, stream=True, **kwargs):
        text = chunk.message.content or ""
        if text:
            yield text
