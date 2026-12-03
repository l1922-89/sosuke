import os
import sys
from pathlib import Path

os.environ.setdefault("SOSUKE_NO_BACKGROUND", "1")  # tests never fetch jobs or call the model in the background
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


import pytest


@pytest.fixture(autouse=True)
def _own_chat_flag(tmp_path, monkeypatch):
    """Tests never see the real app's "user is chatting" flag."""
    from sosuke import llm
    monkeypatch.setattr(llm, "CHAT_FLAG", tmp_path / ".chatting")
