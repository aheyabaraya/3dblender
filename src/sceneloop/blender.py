"""Run headless Blender in its own process: a full install (``BLENDER_EXECUTABLE``) or the ``bpy`` wheel.

Blender is only ever given a file and only ever gives files back, so a crash there cannot take the run with it.
"""

from __future__ import annotations

import importlib.util
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "blender_scripts" / "build_scene.py"


class BlenderError(Exception):
    """``code`` says what kind of failure it is; the log in the draft folder says the rest."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


class Blender:
    def __init__(self, timeout_s: float = 900) -> None:
        self.timeout_s = timeout_s

    def command(self, *args: str) -> list[str]:
        if executable := os.environ.get("BLENDER_EXECUTABLE"):
            if not Path(executable).is_file():
                raise BlenderError("runtime_not_found", "BLENDER_EXECUTABLE is not a file")
            return [executable, "--background", "--factory-startup", "--disable-autoexec",
                    "--python-exit-code", "1", "--python", str(SCRIPT), "--", *args]
        if importlib.util.find_spec("bpy") is None:
            raise BlenderError("runtime_not_found", "install it with `uv sync --extra blender` or set BLENDER_EXECUTABLE")
        return [sys.executable, str(SCRIPT), "--", *args]

    def build(self, folder: Path) -> dict:
        """Build ``plan.json`` in ``folder``. The scene, the images and ``measured.json`` land beside it."""
        log = folder / "blender.log"
        with log.open("w", encoding="utf-8") as out:
            process = subprocess.Popen(self.command(str(folder)), stdout=out, stderr=subprocess.STDOUT,
                                       stdin=subprocess.DEVNULL, start_new_session=os.name != "nt")
            try:
                code = process.wait(self.timeout_s)
            except BaseException as exc:
                _kill(process)
                if isinstance(exc, subprocess.TimeoutExpired):
                    raise BlenderError("timeout", f"no end within {self.timeout_s} s") from None
                raise
        if code:
            tail = log.read_text(encoding="utf-8", errors="replace")[-600:]
            kind = "out_of_memory" if code in (-9, 137) else "crash" if code < 0 else "script_error"
            raise BlenderError(kind, f"exit {code}\n{tail}")
        return json.loads((folder / "measured.json").read_text(encoding="utf-8"))


def _kill(process: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, check=False)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait()
