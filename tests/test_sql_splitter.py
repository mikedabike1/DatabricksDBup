"""Tests for the SQL statement splitter."""

import pytest
from databricks_dbup._sql_splitter import split_statements


class TestSplitStatements:
    def test_single_statement_with_semicolon(self):
        sql = "SELECT 1;"
        assert split_statements(sql) == ["SELECT 1"]

    def test_single_statement_without_semicolon(self):
        sql = "SELECT 1"
        assert split_statements(sql) == ["SELECT 1"]

    def test_multiple_statements(self):
        sql = "SELECT 1; SELECT 2; SELECT 3;"
        assert split_statements(sql) == ["SELECT 1", "SELECT 2", "SELECT 3"]

    def test_empty_string(self):
        assert split_statements("") == []

    def test_only_whitespace(self):
        assert split_statements("   \n\t  ") == []

    def test_discards_empty_statements_between_semicolons(self):
        sql = "SELECT 1;; SELECT 2;"
        assert split_statements(sql) == ["SELECT 1", "SELECT 2"]

    def test_semicolon_inside_single_quoted_string(self):
        sql = "INSERT INTO t VALUES ('hello;world');"
        result = split_statements(sql)
        assert result == ["INSERT INTO t VALUES ('hello;world')"]

    def test_escaped_quote_inside_string(self):
        sql = "INSERT INTO t VALUES ('it''s a test');"
        result = split_statements(sql)
        assert result == ["INSERT INTO t VALUES ('it''s a test')"]

    def test_semicolon_inside_line_comment(self):
        sql = "-- this is a comment; not a splitter\nSELECT 1;"
        result = split_statements(sql)
        assert result == ["-- this is a comment; not a splitter\nSELECT 1"]

    def test_semicolon_inside_block_comment(self):
        sql = "/* comment; here */ SELECT 1;"
        result = split_statements(sql)
        assert result == ["/* comment; here */ SELECT 1"]

    def test_semicolon_inside_backtick_identifier(self):
        # Unlikely but the splitter should handle it gracefully
        sql = "SELECT `col;name` FROM t;"
        result = split_statements(sql)
        assert result == ["SELECT `col;name` FROM t"]

    def test_multiline_create_table(self):
        sql = (
            "CREATE TABLE IF NOT EXISTS foo (\n"
            "    id BIGINT,\n"
            "    name STRING\n"
            ") USING DELTA;\n"
            "CREATE TABLE IF NOT EXISTS bar (\n"
            "    val INT\n"
            ") USING DELTA;"
        )
        result = split_statements(sql)
        assert len(result) == 2
        assert "CREATE TABLE IF NOT EXISTS foo" in result[0]
        assert "CREATE TABLE IF NOT EXISTS bar" in result[1]

    def test_trailing_whitespace_stripped(self):
        sql = "   SELECT 1   ;"
        result = split_statements(sql)
        assert result == ["SELECT 1"]
