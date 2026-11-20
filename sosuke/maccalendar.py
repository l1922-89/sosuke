"""Add events to the Calendar app on macOS.

Writes a standard .ics file (KTProject's ics builder) and opens it with Calendar,
which adds the event after you pick a calendar. Works with iCloud, Google or any
calendar account set up in Calendar.app. Off macOS, the app offers a download.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

from .ics import event_ics

ICS_DIR = Path(__file__).resolve().parent.parent / "data" / "calendar"


def available() -> bool:
    return sys.platform == "darwin" and shutil.which("open") is not None


def event(uid: str, summary: str, day, time_str: str | None = None, minutes: int = 60,
          description: str = "") -> str:
    return event_ics(f"{uid}@sosuke", summary, day, time_str, minutes, description)


def add(uid: str, summary: str, day, time_str: str | None = None, minutes: int = 60,
        description: str = "") -> Path:
    """Write the event and hand it to Calendar.app. Returns the .ics path."""
    ICS_DIR.mkdir(parents=True, exist_ok=True)
    path = ICS_DIR / (re.sub(r"[^\w-]+", "-", uid)[:60] + ".ics")
    path.write_text(event(uid, summary, day, time_str, minutes, description))
    subprocess.run(["open", "-a", "Calendar", str(path)], check=True, timeout=30)
    return path
