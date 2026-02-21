"""Tests for script discovery."""

import hashlib
from pathlib import Path

import pytest

from databricks_dbup._script import SqlScript, discover_scripts


class TestSqlScript:
    def test_read(self, tmp_path):
        f = tmp_path / "001_test.sql"
        f.write_text("SELECT 1;", encoding="utf-8")
        script = SqlScript(name="001_test.sql", path=f)
        assert script.read() == "SELECT 1;"

    def test_checksum_is_sha256(self, tmp_path):
        f = tmp_path / "001_test.sql"
        content = "SELECT 1;"
        f.write_text(content, encoding="utf-8")
        script = SqlScript(name="001_test.sql", path=f)
        expected = hashlib.sha256(content.encode()).hexdigest()
        assert script.checksum() == expected

    def test_checksum_changes_with_content(self, tmp_path):
        f = tmp_path / "001_test.sql"
        f.write_text("SELECT 1;", encoding="utf-8")
        s1 = SqlScript(name="001_test.sql", path=f).checksum()
        f.write_text("SELECT 2;", encoding="utf-8")
        s2 = SqlScript(name="001_test.sql", path=f).checksum()
        assert s1 != s2

    def test_ordering_by_name(self, tmp_path):
        scripts = [
            SqlScript("003_c.sql", tmp_path / "003_c.sql"),
            SqlScript("001_a.sql", tmp_path / "001_a.sql"),
            SqlScript("002_b.sql", tmp_path / "002_b.sql"),
        ]
        assert sorted(scripts)[0].name == "001_a.sql"
        assert sorted(scripts)[-1].name == "003_c.sql"


class TestDiscoverScripts:
    def test_finds_sql_files_sorted(self, tmp_path):
        (tmp_path / "002_b.sql").write_text("SELECT 2;")
        (tmp_path / "001_a.sql").write_text("SELECT 1;")
        (tmp_path / "003_c.sql").write_text("SELECT 3;")

        scripts = discover_scripts(tmp_path)
        assert [s.name for s in scripts] == ["001_a.sql", "002_b.sql", "003_c.sql"]

    def test_ignores_non_sql_files(self, tmp_path):
        (tmp_path / "001_a.sql").write_text("SELECT 1;")
        (tmp_path / "README.md").write_text("# Migrations")
        (tmp_path / "notes.txt").write_text("notes")

        scripts = discover_scripts(tmp_path)
        assert len(scripts) == 1
        assert scripts[0].name == "001_a.sql"

    def test_ignores_subdirectories(self, tmp_path):
        sub = tmp_path / "subdir"
        sub.mkdir()
        (sub / "nested.sql").write_text("SELECT 99;")
        (tmp_path / "001_top.sql").write_text("SELECT 1;")

        scripts = discover_scripts(tmp_path)
        assert len(scripts) == 1
        assert scripts[0].name == "001_top.sql"

    def test_empty_directory_returns_empty_list(self, tmp_path):
        assert discover_scripts(tmp_path) == []

    def test_missing_directory_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            discover_scripts(tmp_path / "does_not_exist")

    def test_case_insensitive_sql_extension(self, tmp_path):
        (tmp_path / "001_upper.SQL").write_text("SELECT 1;")
        scripts = discover_scripts(tmp_path)
        assert len(scripts) == 1
