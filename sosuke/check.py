"""One job check from the command line, for launchd: python -m sosuke.check

Fetches new postings, reads them with the local AI, and sends a macOS alert for strong
new matches. Same work the app does every 2 minutes, but it runs even when the app is closed.
"""
from __future__ import annotations

import logging
import sys
import tomllib
from pathlib import Path

from . import scheduler

SECRETS = Path(__file__).resolve().parent.parent / ".streamlit" / "secrets.toml"


def load_secrets(path: Path = SECRETS) -> dict:
    try:
        return tomllib.loads(path.read_text())
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    status = scheduler.Status()
    scheduler.check_once(status, load_secrets(), read=True)
    logging.getLogger("sosuke.check").info("done: %s new postings", status.last_new)
    return 0 if status.last_check else 1


if __name__ == "__main__":
    sys.exit(main())
