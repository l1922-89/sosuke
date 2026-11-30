"""Turn the background job check on or off as a macOS launchd agent.

When on, macOS runs `python -m sosuke.check` every hour (and at login), even with the app
closed. Output goes to data/check.log. Turning it off removes the agent completely.
"""
from __future__ import annotations

import plistlib
import subprocess
import sys
from pathlib import Path

LABEL = "com.sosuke.jobcheck"
PROJECT = Path(__file__).resolve().parent.parent
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
EVERY_MIN = 60


def plist(python: str = sys.executable, project: Path = PROJECT, every_min: int = EVERY_MIN) -> dict:
    log = str(project / "data" / "check.log")
    return {
        "Label": LABEL,
        "ProgramArguments": [python, "-m", "sosuke.check"],
        "WorkingDirectory": str(project),
        "StartInterval": every_min * 60,
        "RunAtLoad": True,
        "StandardOutPath": log,
        "StandardErrorPath": log,
        "ProcessType": "Background",
        "LowPriorityIO": True,
    }


def is_on(path: Path = PLIST) -> bool:
    return path.exists()


def turn_on(path: Path = PLIST, run=subprocess.run) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    (PROJECT / "data").mkdir(exist_ok=True)
    if path.exists():
        run(["launchctl", "unload", str(path)], capture_output=True)
    path.write_bytes(plistlib.dumps(plist()))
    run(["launchctl", "load", "-w", str(path)], check=True, capture_output=True)


def turn_off(path: Path = PLIST, run=subprocess.run) -> None:
    if path.exists():
        run(["launchctl", "unload", "-w", str(path)], capture_output=True)
        path.unlink()
