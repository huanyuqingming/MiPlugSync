"""PySide6 desktop frontend for MiPlugSync.

The GUI package deliberately keeps all IPC and Windows service operations in
workers.  Importing this package has no Qt or Windows service side effects.
"""

from .state import GuiState

__all__ = ["GuiState", "run_gui"]

def run_gui(minimized: bool = False) -> int:
    """Launch the GUI.  Kept as a function to support the CLI and smoke tests."""
    from .app import run_gui as _run_gui

    return _run_gui(minimized=minimized)
