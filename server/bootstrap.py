"""Install trusted application schema inside the caller's transaction."""

from functools import lru_cache
import sqlite3


@lru_cache(maxsize=128)
def statements(script):
    # sqlite3.executescript commits a pending transaction in legacy mode.
    # Ask SQLite which semicolons really delimit statements (incl. trigger bodies).
    start = 0
    result = []
    for end, char in enumerate(script, 1):
        if char == ";" and sqlite3.complete_statement(script[start:end]):
            result.append(script[start:end])
            start = end
    if script[start:].strip():
        result.append(script[start:])
    return tuple(result)


def install(db, script):
    for sql in statements(script):
        db.execute(sql)
