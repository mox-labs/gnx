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
        data = Path(os.environ.get("XDG_DATA_HOME", ""))
        if not data.is_absolute():  # its specification: a relative one is ignored
            data = Path.home() / ".local" / "share"
        self.path = data.resolve() / "gnx" / "marketplace"
        self.maker = maker
        self._render = render

    def made_by(self) -> str:
        return (self.path / MARK).read_text(encoding="utf-8").strip()

    def state(self) -> Literal["current", "stale", "missing", "foreign"]:
        """By content, against a fresh projection: a release that changed no plugin leaves the
        folder current, and an edit by hand does not."""
        if not os.path.lexists(self.path):
            return "missing"
        if not self._ours():
            return "foreign"
        with tempfile.TemporaryDirectory(prefix="gnx-plugins-") as fresh:
            self._render(Path(fresh))
            differs = tree_differs(self.path, Path(fresh))
        return "current" if differs == [f"only in existing: {MARK}"] else "stale"

    def _ours(self) -> bool:
        mark = self.path / MARK
        return mark.is_file() and not mark.is_symlink() and not self.path.is_symlink()

    def write(self) -> None:
        """Render beside the folder, then swap. Whatever stops the swap, an interruption
        included, the old folder is put back, and it is deleted only once another is in place."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=".marketplace-", dir=self.path.parent))
        new, old = staging / "new", staging / "old"
        try:
            self._render(new)
            (new / MARK).write_text(f"{self.maker}\n", encoding="utf-8")
            if os.path.lexists(self.path):
                if not self._ours():
                    raise FileExistsError(f"gnx did not make {self.path}")
                self.path.rename(old)
            if os.path.lexists(self.path):
                raise FileExistsError(f"another run, or program, wrote {self.path} meanwhile")
            new.rename(self.path)
        finally:
            if old.exists() and not os.path.lexists(self.path):
                old.rename(self.path)
            if self._ours() or not old.exists():
                shutil.rmtree(staging, ignore_errors=True)
