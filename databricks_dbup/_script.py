"""Script model and directory-based discovery."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class SqlScript:
    """Represents a single SQL script file."""

    #: Bare filename, e.g. ``001_create_users.sql``.  Used as the
    #: identity key in the journal.
    name: str
    path: Path

    def read(self) -> str:
        """Return the full SQL text of the script."""
        return self.path.read_text(encoding="utf-8")

    def checksum(self) -> str:
        """Return a SHA-256 hex digest of the script content."""
        return hashlib.sha256(self.read().encode()).hexdigest()

    def __lt__(self, other: "SqlScript") -> bool:  # for sorted()
        return self.name < other.name


def discover_scripts(directory: str | Path) -> list[SqlScript]:
    """Return all ``*.sql`` files in *directory*, sorted by filename.

    Sub-directories are **not** searched; only files at the top level
    of *directory* are returned.

    Raises :class:`FileNotFoundError` if *directory* does not exist.
    """
    directory = Path(directory)
    if not directory.is_dir():
        raise FileNotFoundError(f"Script directory not found: {directory}")

    scripts = [
        SqlScript(name=p.name, path=p)
        for p in directory.iterdir()
        if p.suffix.lower() == ".sql" and p.is_file()
    ]
    return sorted(scripts)
