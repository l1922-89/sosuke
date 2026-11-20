"""Talking to the local model through Ollama."""
from __future__ import annotations

from collections.abc import Iterator

DEFAULT_MODEL = "qwen3:8b"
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
