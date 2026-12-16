-- ExamVault Database Initialization & Isolation Script (PostgreSQL 15+)
--
-- Purpose:
--   Initializes two isolated roles and databases for ExamVault:
--     1. review_user  / review_db   (owned by review_user, for submission-review-service)
--     2. catalog_user / catalog_db  (owned by catalog_user, for catalog-service)
--   Enforces strict database-level and schema-level isolation so neither service
--   role can connect to or access the other service's database or public schema.
--   Application tables (`submissions` and `verified_exams`) are NOT created here;
--   each microservice auto-creates its table on startup.
--
-- Requirements:
--   - PostgreSQL 15+ client (`psql`) for `\getenv` support.
--   - Execute as a PostgreSQL superuser / cluster administrator (e.g., POSTGRES_USER).
--   - Do NOT pass `--single-transaction` (`-1`) to psql because CREATE DATABASE
--     cannot execute inside a transaction block.
--
-- Environment Variable Overrides (Step 2 / Docker & manual psql):
--   Defaults below match `.env.example` placeholders and can be overridden via
--   exported environment variables read with `\getenv`:
--     REVIEW_DB_NAME, REVIEW_DB_USER, REVIEW_DB_PASSWORD
--     CATALOG_DB_NAME, CATALOG_DB_USER, CATALOG_DB_PASSWORD
--   In Step 2 (e.g., mounted as `/docker-entrypoint-initdb.d/init.sql`), the official
--   Postgres container runs this script via `psql` with container env vars inherited.
--   For manual execution:
--     REVIEW_DB_PASSWORD=... CATALOG_DB_PASSWORD=... psql -U "$POSTGRES_USER" -d postgres -f db/init.sql

\set ON_ERROR_STOP on

-- 1. Set defaults matching .env.example placeholders, then override from environment.
\set review_db_name 'review_db'
\set review_db_user 'review_user'
\set review_db_password 'CHANGE_ME_REVIEW_DB_PASSWORD'

\set catalog_db_name 'catalog_db'
\set catalog_db_user 'catalog_user'
\set catalog_db_password 'CHANGE_ME_CATALOG_DB_PASSWORD'

\getenv review_db_name REVIEW_DB_NAME
\getenv review_db_user REVIEW_DB_USER
\getenv review_db_password REVIEW_DB_PASSWORD

\getenv catalog_db_name CATALOG_DB_NAME
\getenv catalog_db_user CATALOG_DB_USER
\getenv catalog_db_password CATALOG_DB_PASSWORD

-- 2. Create or update least-privilege roles (idempotent).
SELECT CASE
    WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'review_db_user') THEN
        format(
            'ALTER ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION PASSWORD %L',
            :'review_db_user',
            :'review_db_password'
        )
    ELSE
        format(
            'CREATE ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION PASSWORD %L',
            :'review_db_user',
            :'review_db_password'
        )
END
\gexec

SELECT CASE
    WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'catalog_db_user') THEN
        format(
            'ALTER ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION PASSWORD %L',
            :'catalog_db_user',
            :'catalog_db_password'
        )
    ELSE
        format(
            'CREATE ROLE %I WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION PASSWORD %L',
            :'catalog_db_user',
            :'catalog_db_password'
        )
END
\gexec

-- 3. Create isolated databases if missing (via \gexec outside transaction blocks), then ensure ownership.
SELECT format(
    'CREATE DATABASE %I OWNER %I',
    :'review_db_name',
    :'review_db_user'
)
WHERE NOT EXISTS (
    SELECT 1 FROM pg_database WHERE datname = :'review_db_name'
)
\gexec

SELECT format(
    'ALTER DATABASE %I OWNER TO %I',
    :'review_db_name',
    :'review_db_user'
)
\gexec

SELECT format(
    'CREATE DATABASE %I OWNER %I',
    :'catalog_db_name',
    :'catalog_db_user'
)
WHERE NOT EXISTS (
    SELECT 1 FROM pg_database WHERE datname = :'catalog_db_name'
)
\gexec

SELECT format(
    'ALTER DATABASE %I OWNER TO %I',
    :'catalog_db_name',
    :'catalog_db_user'
)
\gexec

-- 4. Enforce strict database-level isolation.
REVOKE ALL ON DATABASE :"review_db_name" FROM PUBLIC;
REVOKE ALL ON DATABASE :"review_db_name" FROM :"catalog_db_user";
GRANT ALL ON DATABASE :"review_db_name" TO :"review_db_user";

REVOKE ALL ON DATABASE :"catalog_db_name" FROM PUBLIC;
REVOKE ALL ON DATABASE :"catalog_db_name" FROM :"review_db_user";
GRANT ALL ON DATABASE :"catalog_db_name" TO :"catalog_db_user";

-- 5. Enforce strict schema-level isolation inside review_db.
\connect :"review_db_name"

REVOKE ALL ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM :"catalog_db_user";
GRANT ALL ON SCHEMA public TO :"review_db_user";
ALTER SCHEMA public OWNER TO :"review_db_user";

-- 6. Enforce strict schema-level isolation inside catalog_db.
\connect :"catalog_db_name"

REVOKE ALL ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM :"review_db_user";
GRANT ALL ON SCHEMA public TO :"catalog_db_user";
ALTER SCHEMA public OWNER TO :"catalog_db_user";
