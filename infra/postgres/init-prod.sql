-- Runs once when the production volume is created. Role, password and database come from POSTGRES_* env.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS auth;
