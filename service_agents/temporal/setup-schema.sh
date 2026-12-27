#!/bin/sh
# Makes Temporal's two databases and their tables in Postgres, or brings them up to the version of this admin-tools image.
# Run it before the server of the same version, as often as you like. For docker-compose.temporal.yml and for Terraform (RDS).
#
# Needs: POSTGRES_SEEDS (the host), POSTGRES_USER, POSTGRES_PWD. Optional: DB_PORT (5432).
# TLS, as RDS wants it: SQL_TLS=true, with SQL_TLS_CA_FILE to check the server's certificate, or else
# SQL_TLS_DISABLE_HOST_VERIFICATION=true. temporal-sql-tool reads these itself.
# See https://docs.temporal.io/self-hosted-guide/visibility/postgresql
set -eu

: "${POSTGRES_SEEDS:?POSTGRES_SEEDS is not set}"
: "${POSTGRES_USER:?POSTGRES_USER is not set}"
: "${POSTGRES_PWD:?POSTGRES_PWD is not set}"
export SQL_PASSWORD="$POSTGRES_PWD"  # So that it isn't on a command line
SCHEMAS=/etc/temporal/schema/postgresql/v12

sql() {  # sql DATABASE COMMAND...
    database="$1"
    shift
    temporal-sql-tool --plugin postgres12 --ep "$POSTGRES_SEEDS" -p "${DB_PORT:-5432}" -u "$POSTGRES_USER" --db "$database" "$@"
}

waited=0
until nc -z -w 3 "$POSTGRES_SEEDS" "${DB_PORT:-5432}"; do
    waited=$((waited + 1))
    [ "$waited" -lt 60 ] || { echo "Postgres can't be reached"; exit 1; }
    sleep 2
done

prepare() {  # prepare DATABASE SCHEMA
    if ! made=$(sql "$1" create-database 2>&1); then
        case "$made" in
            *"already exists"*) echo "$1: the database is there" ;;
            *) echo "$made"; exit 1 ;;
        esac
    fi
    # setup-schema starts the versions over, so only a database without tables gets it
    if ! updated=$(sql "$1" update-schema -d "$SCHEMAS/$2/versioned" 2>&1); then
        case "$updated" in
            *schema_version*)
                sql "$1" setup-schema -v 0.0
                sql "$1" update-schema -d "$SCHEMAS/$2/versioned"
                ;;
            *) echo "$updated"; exit 1 ;;
        esac
    fi
    echo "$1: the schema is up to date"
}

prepare temporal temporal
prepare temporal_visibility visibility
