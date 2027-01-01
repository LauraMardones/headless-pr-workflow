"""Discover dispatcher shell files counted by the refinement and CI gates."""

from __future__ import annotations

import re
from pathlib import Path

# `source "$SCRIPT_DIR/lib/x.sh"` or `. "$SCRIPT_DIR/lib/x.sh"`, quoted or not.
SOURCE_LINE = re.compile(r"""^\s*(?:source|\.)\s+["']?\$\{?SCRIPT_DIR\}?/lib/([\w.-]+\.sh)["']?\s*(?:#.*)?$""")


def sourced_libs(path: Path) -> list[str]:
    return [m.group(1) for line in path.read_text(encoding="utf-8").splitlines()
            if (m := SOURCE_LINE.match(line))]


def counted_files(scripts: Path) -> list[Path]:
    """``scripts/dispatcher-*.sh`` and every ``scripts/lib/*.sh`` they source, directly or through a library."""
    files = sorted(scripts.glob("dispatcher-*.sh"))
    seen = {path.name for path in files}
    queue = list(files)
    while queue:
        for name in sourced_libs(queue.pop(0)):
            lib = scripts / "lib" / name
            if f"lib/{name}" not in seen and lib.is_file():
                seen.add(f"lib/{name}")
                files.append(lib)
                queue.append(lib)
    return files
