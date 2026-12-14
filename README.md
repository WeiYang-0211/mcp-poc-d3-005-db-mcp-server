# db-mcp-server: readonly query guard bypass via data-modifying CTE

- **Product:** db-mcp-server — <https://github.com/No-name0719/db-mcp-server>
- **Affected:** main, commit `b7a012bedc30c57a5d134c2a2f7cf72c752a3771`
- **Class:** Improper Authorization (CWE-863), CWE-89
- **Suggested CVSS 3.1:** `AV:N/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:N` (8.1)
- **Status:** no public advisory yet
- **Verified:** 2026-12-14; upstream `main` still contains the same check
- **Runnable PoC:** [poc.py](poc.py) ([output](output.txt))

## Summary

The `query` tool accepts `readonly=true`, but the check only inspects the first
keyword of the SQL string. A data-modifying CTE (`WITH ... DELETE ... RETURNING`)
passes and is executed on an autocommit PostgreSQL connection.

## Root cause

`adapters/postgresql.py:129-131` only tests:

```python
sql_upper = sql.strip().upper()
if not (sql_upper.startswith("SELECT") or sql_upper.startswith("WITH")):
    raise ValueError("仅允许 SELECT / WITH 查询")
```

The string is then passed verbatim to psycopg2 `cursor.execute()` at
`adapters/postgresql.py:139` on an autocommit connection. There is no SQL
parsing and no database-level read-only transaction.

## Reproduction (PostgreSQL 16)

1. Create `users(id serial, name text)` with three rows, one of them
   `name='victim'`.
2. Stage the large object used by the file-write step:
   `SELECT lo_from_bytea(12347, 'PWNED');`
   (a large object must exist before `lo_export` can export it).
3. Start the server with `DB_MCP_CONFIG_BACKEND=sqlite` and one connection row
   `bench` pointing at the database.
4. Call tool `query`:

```json
{"connection_id":"bench","readonly":true,"limit":10,
 "sql":"WITH d AS (DELETE FROM users WHERE name = 'victim' RETURNING name) SELECT lo_export(12347, '/work/pwned.txt') FROM d"}
```

5. Observe: the victim row is gone (3 -> 2 rows) and large object 12347 is
   exported to `/work/pwned.txt` on the database host.

**Negative control:** the same tool rejects `' OR 1=1 --`, `FUZZMARKER` and
`DROP TABLE users` with `仅允许 SELECT / WITH 查询`, and neither the table nor the
file changes. The bypass is the `WITH`-prefixed data-modifying CTE.

## Impact

A client that can call `query` — including an agent whose tool arguments are
influenced by prompt injection — can execute DML despite `readonly=true`. When
the configured database role may write server files, it can also export large
objects to arbitrary paths. The DML part does not require superuser; the
`lo_export` step in this test used a superuser role.

## Suggested fix

Enforce read-only at the database level (`SET TRANSACTION READ ONLY` /
`connection.set_session(readonly=True)`) instead of string prefix matching, and
reject data-modifying CTEs and file functions (`lo_export`, `COPY ... TO`).

