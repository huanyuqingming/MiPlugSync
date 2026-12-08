from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from miplug_sync.service import service_entry

raise SystemExit(service_entry(sys.argv[1:]))
