"""
Splits a SQL string into individual executable statements.

Handles single-line comments (--), block comments (/* */),
single-quoted strings, and backtick-quoted identifiers so that
semicolons inside those constructs are not treated as statement
terminators.
"""


def split_statements(sql: str) -> list[str]:
    """Return a list of individual SQL statements from *sql*.

    Empty statements (whitespace only) are discarded.  Statements do
    not include the trailing semicolon.
    """
    statements: list[str] = []
    current: list[str] = []

    in_single_quote = False
    in_backtick = False
    in_line_comment = False
    in_block_comment = False

    i = 0
    n = len(sql)

    while i < n:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""

        # ── inside a line comment ──────────────────────────────────────
        if in_line_comment:
            current.append(ch)
            if ch == "\n":
                in_line_comment = False

        # ── inside a block comment ─────────────────────────────────────
        elif in_block_comment:
            current.append(ch)
            if ch == "*" and nxt == "/":
                current.append(nxt)
                i += 1
                in_block_comment = False

        # ── inside a single-quoted string ──────────────────────────────
        elif in_single_quote:
            current.append(ch)
            if ch == "'" and nxt == "'":   # escaped quote ''
                current.append(nxt)
                i += 1
            elif ch == "'":
                in_single_quote = False

        # ── inside a backtick-quoted identifier ────────────────────────
        elif in_backtick:
            current.append(ch)
            if ch == "`":
                in_backtick = False

        # ── normal context ─────────────────────────────────────────────
        elif ch == "-" and nxt == "-":
            in_line_comment = True
            current.append(ch)

        elif ch == "/" and nxt == "*":
            in_block_comment = True
            current.append(ch)

        elif ch == "'":
            in_single_quote = True
            current.append(ch)

        elif ch == "`":
            in_backtick = True
            current.append(ch)

        elif ch == ";":
            stmt = "".join(current).strip()
            if stmt:
                statements.append(stmt)
            current = []

        else:
            current.append(ch)

        i += 1

    # Trailing statement without a closing semicolon
    remaining = "".join(current).strip()
    if remaining:
        statements.append(remaining)

    return statements
