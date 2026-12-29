"""The folder a person's plugins are projected into, in their data directory."""

from __future__ import annotations

import os
import shutil
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from gnx.adapters._out.projection import tree_differs

#: Says gnx made the folder, and which gnx: a folder without it is never written or removed.
MARK = ".made-by-gnx"


class LocalFolder:
    def __init__(self, maker: str, render: Callable[[Path], object]) -> None:
        data = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
        self.path = Path(data).resolve() / "gnx" / "marketplace"
        self.maker = maker
        self._render = render

    def made_by(self) -> str:
        return (self.path / MARK).read_text(encoding="utf-8").strip()

    def state(self) -> Literal["current", "stale", "missing", "foreign"]:
        """By content, against a fresh projection: a release that changed no plugin leaves the
        folder current, and an edit by hand does not."""
        if not os.path.lexists(self.path):
            return "missing"
        if self.path.is_symlink() or not (self.path / MARK).is_file():
            return "foreign"
        with tempfile.TemporaryDirectory(prefix="gnx-plugins-") as fresh:
            self._render(Path(fresh))
            differs = [d for d in tree_differs(self.path, Path(fresh)) if not d.endswith(MARK)]
        return "stale" if differs else "current"

    def write(self) -> None:
        """Render beside the folder, then swap, so that no reader finds half of one."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=".marketplace-", dir=self.path.parent))
        try:
            new, old = staging / "new", staging / "old"
            self._render(new)
            (new / MARK).write_text(f"{self.maker}\n", encoding="utf-8")
            if self.path.exists():
                self.path.rename(old)
            try:
                new.rename(self.path)
            except OSError:
                if old.exists():
                    old.rename(self.path)
                raise
        finally:
            shutil.rmtree(staging, ignore_errors=True)
