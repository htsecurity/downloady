"""Where Downloady may write. Defence in depth for whoever holds the API token: no file may
land in a hidden folder (``.ssh``, ``.config``…), the app's own folders, the Python install
or ``~/Library`` (LaunchAgents), whatever the download folder and templates say."""

from __future__ import annotations

import sys
from pathlib import Path

from downloady.paths import config_dir, data_dir


def protected_roots() -> list[Path]:
    """Folders downloads must never go into."""
    roots = [config_dir(), data_dir(), Path(sys.prefix), Path(sys.base_prefix)]
    if sys.platform == "darwin":
        roots.append(Path.home() / "Library")
    return [root.expanduser().resolve() for root in roots]


def sensitive_reason(path: Path) -> str | None:
    """Why ``path`` (a folder or a file) must not be written, or ``None`` when it is fine."""
    resolved = path.expanduser().resolve()
    if resolved.parent == resolved:
        return "a filesystem root is refused"
    if any(part.startswith(".") for part in resolved.parts[1:]):
        return "hidden folders are refused"
    for root in protected_roots():
        if resolved == root or resolved.is_relative_to(root):
            return "it is inside Downloady's or Python's own folders"
    return None
