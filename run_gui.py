from __future__ import annotations

import argparse
import site
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV_SCRIPTS = ROOT / ".venv" / "Scripts"
VENV_SITE = ROOT / ".venv" / "Lib" / "site-packages"


def _base_pythonw() -> Path | None:
    """Return Anaconda's root pythonw when launched through the venv shim."""
    try:
        if Path(sys.executable).resolve().parent != VENV_SCRIPTS.resolve():
            return None
        config = ROOT / ".venv" / "pyvenv.cfg"
        for line in config.read_text(encoding="utf-8").splitlines():
            if line.lower().startswith("home ="):
                candidate = Path(line.split("=", 1)[1].strip()) / "pythonw.exe"
                if candidate.is_file():
                    return candidate
    except OSError:
        pass
    return None


def _bootstrap() -> None:
    base_pythonw = _base_pythonw()
    if base_pythonw:
        # The venv pythonw.exe is a redirector. Start Anaconda's root
        # interpreter and exit the shim so the taskbar button belongs to the
        # process that sets the AppUserModelID and creates the Qt window.
        subprocess.Popen(
            [str(base_pythonw), str(Path(__file__).resolve()), *sys.argv[1:]],
            close_fds=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        raise SystemExit(0)

    if VENV_SITE.is_dir():
        site.addsitedir(str(VENV_SITE))
        sys.path.insert(0, str(VENV_SITE))
    sys.path.insert(0, str(ROOT))


_bootstrap()

from miplug_sync.appid import set_app_user_model_id

set_app_user_model_id()

from miplug_sync.gui import run_gui


def main() -> int:
    parser = argparse.ArgumentParser(description="MiPlugSync desktop frontend")
    parser.add_argument("--minimized", action="store_true", help="Start hidden in the notification area")
    parser.add_argument("--exit", action="store_true", help="Ask the running GUI instance to exit")
    args = parser.parse_args()
    if args.exit:
        from miplug_sync.gui.app import request_existing_instance_exit

        return 0 if request_existing_instance_exit() else 1
    return run_gui(minimized=args.minimized)


if __name__ == "__main__":
    raise SystemExit(main())
