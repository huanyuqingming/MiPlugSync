from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    if Path(sys.executable).name.lower() == "miplugsyncservice.exe":
        from miplug_sync.service import service_entry

        return service_entry(sys.argv[1:])

    from run_gui import main as gui_main

    return gui_main()


if __name__ == "__main__":
    raise SystemExit(main())
