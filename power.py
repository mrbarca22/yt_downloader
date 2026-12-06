"""Power actions for 'when the queue finishes' (Qt-free so the command table is unit-testable)."""
from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

log = logging.getLogger("ytdl.power")

NONE, SLEEP, HIBERNATE, SHUTDOWN = "none", "sleep", "hibernate", "shutdown"
LABELS = {
    NONE: "Do nothing",
    SLEEP: "Sleep",
    HIBERNATE: "Hibernate",
    SHUTDOWN: "Shut down",
}


def is_wsl() -> bool:
    """True inside Windows Subsystem for Linux, where the *Windows* machine is what should power off."""
    try:
        return "microsoft" in Path("/proc/version").read_text().lower()
    except OSError:
        return False


def command_for(action: str, platform: str | None = None, wsl: bool | None = None) -> list[str] | None:
    """The command that performs `action` here, or None when this system can't do it."""
    plat = platform or sys.platform
    on_wsl = is_wsl() if wsl is None else wsl
    if plat.startswith("win") or (plat.startswith("linux") and on_wsl):
        table = {
            SLEEP: ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
            HIBERNATE: ["shutdown.exe", "/h"],
            SHUTDOWN: ["shutdown.exe", "/s", "/t", "0"],
        }
    elif plat == "darwin":
        table = {
            SLEEP: ["pmset", "sleepnow"],
            SHUTDOWN: ["osascript", "-e", 'tell application "System Events" to shut down'],
        }
    else:
        table = {
            SLEEP: ["systemctl", "suspend"],
            HIBERNATE: ["systemctl", "hibernate"],
            SHUTDOWN: ["systemctl", "poweroff"],
        }
    return table.get(action)


def available_actions(platform: str | None = None, wsl: bool | None = None) -> list[str]:
    return [NONE] + [a for a in (SLEEP, HIBERNATE, SHUTDOWN) if command_for(a, platform, wsl)]


def run(action: str) -> tuple[bool, str]:
    """Carry out `action`. Returns (ok, message); the message explains a failure."""
    cmd = command_for(action)
    if cmd is None:
        return False, f"'{LABELS.get(action, action)}' is not supported on this system."
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("Power action %s failed: %s", action, exc)
        return False, str(exc)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip() or f"exit code {proc.returncode}"
        log.warning("Power action %s failed: %s", action, err)
        return False, err
    return True, ""
