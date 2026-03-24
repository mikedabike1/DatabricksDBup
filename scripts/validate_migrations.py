#!/usr/bin/env python3
"""
validate_migrations.py
======================
Validates that all SQL files in the migrations directory follow the naming
convention and have no duplicate version numbers.

Naming convention: V###__short_description.sql
  - ### = zero-padded integer with at least 3 digits (e.g. 001, 012, 100)
  - short_description = alphanumeric + underscores only
  - Extension must be .sql (case-insensitive)

Usage (called by GitLab CI):
    python scripts/validate_migrations.py migrations/
"""

import re
import sys
from pathlib import Path

PATTERN = re.compile(r"^V(\d{3,})__(\w+)\.sql$", re.IGNORECASE)


def validate(migrations_dir: str) -> bool:
    path = Path(migrations_dir)
    if not path.is_dir():
        print(f"ERROR: '{migrations_dir}' is not a directory.")
        return False

    files = sorted(p.name for p in path.iterdir() if p.is_file())
    sql_files = [f for f in files if f.lower().endswith(".sql")]

    if not sql_files:
        print("WARNING: No .sql files found in migrations directory.")
        return True

    errors: list[str] = []
    versions_seen: dict[int, str] = {}

    for filename in sql_files:
        m = PATTERN.match(filename)
        if not m:
            errors.append(
                f"  BAD NAME  : '{filename}'  "
                f"(expected V###__description.sql, e.g. V001__create_schema.sql)"
            )
            continue

        version_int = int(m.group(1))
        if version_int in versions_seen:
            errors.append(
                f"  DUPLICATE : '{filename}' shares version {version_int:03d} "
                f"with '{versions_seen[version_int]}'"
            )
        else:
            versions_seen[version_int] = filename

    # Check for gaps (warn, not error)
    if versions_seen:
        sorted_versions = sorted(versions_seen.keys())
        for i, v in enumerate(sorted_versions):
            expected = sorted_versions[0] + i
            if v != expected:
                print(
                    f"WARNING: Version gap detected – expected V{expected:03d} "
                    f"but found V{v:03d}."
                )

    if errors:
        print(f"VALIDATION FAILED ({len(errors)} error(s)):\n")
        for e in errors:
            print(e)
        return False

    print(
        f"VALIDATION PASSED – {len(sql_files)} migration file(s) OK, "
        f"versions {min(versions_seen):03d}–{max(versions_seen):03d}."
    )
    for filename in sql_files:
        print(f"  ✓ {filename}")
    return True


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(f"Usage: {sys.argv[0]} <migrations_dir>")
        sys.exit(1)

    ok = validate(sys.argv[1])
    sys.exit(0 if ok else 1)
