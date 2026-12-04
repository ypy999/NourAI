-- Create isolated integration test database alongside jebrex_dev
SELECT 'CREATE DATABASE jebrex_test OWNER jebrex_dev'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'jebrex_test')\gexec

\connect jebrex_dev
CREATE EXTENSION IF NOT EXISTS pgcrypto;

\connect jebrex_test
CREATE EXTENSION IF NOT EXISTS pgcrypto;
