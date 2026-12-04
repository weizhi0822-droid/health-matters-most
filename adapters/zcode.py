"""ZCode CLI adapter — reads ``~/.zcode/cli/db/db.sqlite`` (read-only).

ZCode's db uses the *old* OpenCode schema (``message`` + ``part``), so this
is a thin subclass of ``adapters.opencode.OpenCodeAdapter`` that only changes
the platform name and the db location. Human-vs-runtime filtering lives in
the shared old-schema reader (``semantics.origin == "real_user"``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from .opencode import OpenCodeAdapter


class ZCodeAdapter(OpenCodeAdapter):
    name = "zcode"
    platform = name
    agent_label = name

    def __init__(self, home: Optional[str] = None, paths: Optional[list[str]] = None):
        super().__init__(home=home, paths=paths)

    def _candidate_dbs(self) -> list[Path]:
        dbs: list[Path] = []
        p = self.home / ".zcode" / "cli" / "db" / "db.sqlite"
        if p.is_file():
            dbs.append(p)
        for ep in self.extra_paths:
            if ep.is_file() and ep.suffix.lower() in (".sqlite", ".db"):
                dbs.append(ep)
            elif ep.is_dir():
                cand = ep / "db.sqlite"
                if cand.is_file():
                    dbs.append(cand)
        return dbs
