# Run by the job "ingestion-db-init", with psql, as the database's master user. It makes the hub's and Airflow's users and databases,
# and lets each user into its own database only. Safe to run again, and after a new password. Passwords come from files.
set -eu
export PGPASSWORD="$(cat "$SECRETS_DIR/INGESTION_DB_PASSWORD")"
export HUB_PASSWORD="$(cat "$SECRETS_DIR/HUB_DB_PASSWORD")"
export AIRFLOW_PASSWORD="$(cat "$SECRETS_DIR/AIRFLOW_DB_PASSWORD")"

psql --no-psqlrc --quiet --set ON_ERROR_STOP=1 <<'SQL'
\set hub_password `printf %s "$HUB_PASSWORD"`
\set airflow_password `printf %s "$AIRFLOW_PASSWORD"`
SELECT format('CREATE ROLE %I LOGIN', name) FROM (VALUES ('hub'), ('airflow')) AS wanted(name)
  WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = name) \gexec
ALTER ROLE hub PASSWORD :'hub_password';
ALTER ROLE airflow PASSWORD :'airflow_password';
-- The master of an RDS database isn't a superuser. To give a database an owner it has to be a member of that role
GRANT hub, airflow TO CURRENT_USER;
SELECT format('CREATE DATABASE %I OWNER %I', name, name) FROM (VALUES ('hub'), ('airflow')) AS wanted(name)
  WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = name) \gexec
REVOKE ALL ON DATABASE hub, airflow FROM PUBLIC;
SQL
echo "The users and databases are ready"
