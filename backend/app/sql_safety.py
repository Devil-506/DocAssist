"""
SQL safety validation shared by both database modes.

IMPORTANT — this validator is a bug-catching layer, not THE security
boundary. The real, load-bearing security boundary for live query mode is
a read-only database user at the database level (see backend README). This
code can have bugs; a database permission enforced by the database engine
itself cannot be bypassed by a clever prompt no matter what this Python
code does wrong. Never point live-query mode at a database user that can
write, regardless of how much you trust this validator.
"""
from __future__ import annotations

import re

# Any of these appearing as a whole word anywhere in the query is grounds
# for rejection. A legitimate read-only analytics SELECT never needs any
# of them — if one shows up, something is wrong, whether that's a
# hallucinated query, a prompt injection attempt, or a bug.
FORBIDDEN_KEYWORDS = [
    "INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "CREATE", "TRUNCATE",
    "GRANT", "REVOKE", "EXEC", "EXECUTE", "ATTACH", "DETACH", "PRAGMA",
    "REPLACE", "MERGE", "VACUUM", "REINDEX", "CALL",
]

_FORBIDDEN_PATTERN = re.compile(
    r"\b(" + "|".join(FORBIDDEN_KEYWORDS) + r")\b", re.IGNORECASE
)


class UnsafeSQLError(ValueError):
    pass


def validate_select_only(sql: str, allowed_tables: list[str] | None = None) -> str:
    """Raises UnsafeSQLError if the query is anything other than a single,
    read-only SELECT touching only allowed_tables (when given). Returns the
    cleaned query on success."""
    cleaned = sql.strip()
    if not cleaned:
        raise UnsafeSQLError("Requête vide.")

    # Strip exactly one trailing semicolon (normal), but reject anything
    # that looks like a second statement after it — this is the classic
    # "; DROP TABLE ..." injection shape.
    body = cleaned.rstrip(";").strip()
    if ";" in body:
        raise UnsafeSQLError("Plusieurs instructions SQL détectées — une seule requête SELECT est autorisée.")

    if not re.match(r"^SELECT\b", body, re.IGNORECASE):
        raise UnsafeSQLError("Seules les requêtes SELECT sont autorisées.")

    match = _FORBIDDEN_PATTERN.search(body)
    if match:
        raise UnsafeSQLError(f"Mot-clé interdit détecté : {match.group(1)}")

    # Reject comment markers — a common way to smuggle extra SQL past
    # naive checks (`SELECT 1 -- ; DROP TABLE x`).
    if "--" in body or "/*" in body:
        raise UnsafeSQLError("Les commentaires SQL ne sont pas autorisés dans une requête générée.")

    if allowed_tables:
        referenced = extract_table_names(body)
        allowed_lower = {t.lower() for t in allowed_tables}
        disallowed = [t for t in referenced if t.lower() not in allowed_lower]
        if disallowed:
            raise UnsafeSQLError(
                f"Table(s) non autorisée(s) : {', '.join(disallowed)}. "
                f"Tables autorisées : {', '.join(allowed_tables)}"
            )

    return body


# Matches a table reference right after FROM/JOIN in any of the forms SQL
# dialects actually use for identifiers: bare (`users`), double-quoted
# (`"users"`, standard SQL / Postgres), backtick (`` `users` ``, MySQL),
# or bracketed (`[users]`, SQL Server). Earlier versions of this pattern
# only matched the bare form, so `SELECT * FROM "users"` extracted NO
# table name at all — the allowlist check below saw an empty list and let
# it straight through. This is still a defense-in-depth layer on top of
# the database-level read-only user, not a substitute for it.
_TABLE_REF_PATTERN = re.compile(
    r'\b(?:FROM|JOIN)\s+(?:"([^"]+)"|`([^`]+)`|\[([^\]]+)\]|([a-zA-Z_][a-zA-Z0-9_.]*))',
    re.IGNORECASE,
)


def extract_table_names(sql: str) -> list[str]:
    """Best-effort extraction of table names following FROM/JOIN. This is
    NOT a full SQL parser and can be fooled by sufficiently exotic SQL —
    it's a defense-in-depth layer on top of the database-level read-only
    user, not a substitute for it."""
    names = []
    for match in _TABLE_REF_PATTERN.finditer(sql):
        name = next(g for g in match.groups() if g is not None)
        # "schema.table" -> keep the table part for the allowlist check.
        names.append(name.rsplit(".", 1)[-1])
    return list(dict.fromkeys(names))  # dedupe, keep order
