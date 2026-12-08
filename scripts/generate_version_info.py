from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from miplug_sync import __version__


def render(template: Path, values: dict[str, str]) -> str:
    text = template.read_text(encoding="utf-8")
    for key, value in values.items():
        text = text.replace(f"__{key}__", value)
    return text


def main() -> int:
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", __version__)
    if not match:
        raise SystemExit(f"Unsupported version format: {__version__}")
    parts = tuple(int(part) for part in match.groups())
    common = {
        "VERSION_TUPLE": "(" + ", ".join(str(part) for part in (*parts, 0)) + ")",
        "VERSION": __version__,
    }
    gui = render(
        ROOT / "packaging" / "version_info.txt.in",
        {
            **common,
            "FILE_DESCRIPTION": "MiPlugSync",
            "PRODUCT_NAME": "MiPlugSync",
            "INTERNAL_NAME": "MiPlugSync",
            "ORIGINAL_FILENAME": "MiPlugSync.exe",
        },
    )
    service = (ROOT / "packaging" / "version_info_service.txt.in").read_text(encoding="utf-8")
    for key, value in common.items():
        service = service.replace(f"__{key}__", value)

    output_dir = ROOT / "build"
    output_dir.mkdir(parents=True, exist_ok=True)
    outputs = {
        output_dir / "version_info_gui.txt": gui,
        output_dir / "version_info_service.txt": service,
        output_dir / "version_info.txt": gui,
        output_dir / "version.iss": (
            f'#define AppVersion "{__version__}"\n'
            f'#define OutputBaseFilename "MiPlugSync-Setup-v{__version__}"\n'
        ),
    }
    for path, content in outputs.items():
        path.write_text(content, encoding="utf-8")
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
