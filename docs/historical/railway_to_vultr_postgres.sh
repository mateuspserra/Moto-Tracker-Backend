#!/usr/bin/env bash
set -euo pipefail

# Historico: helper usado apenas na migracao inicial Railway -> VM Vultr.
# A operacao atual deve usar os servicos locais da VM e backups da propria VM.

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/.." && pwd)"

cd "${REPO_ROOT}"

ENV_FILE="${ENV_FILE:-.env.vultr}"
COMPOSE_FILE="${COMPOSE_FILE:-docker-compose.vultr.yml}"
BACKUP_DIR="${BACKUP_DIR:-backups}"

env_value() {
  local key="$1"
  local value=""

  if [ -f "${ENV_FILE}" ]; then
    value="$(grep -E "^${key}=" "${ENV_FILE}" | tail -n 1 | cut -d= -f2- || true)"
    value="${value%$'\r'}"
    value="${value%\"}"
    value="${value#\"}"
    value="${value%\'}"
    value="${value#\'}"
  fi

  printf '%s' "${value}"
}

POSTGRES_DB="${POSTGRES_DB:-$(env_value POSTGRES_DB)}"
POSTGRES_USER="${POSTGRES_USER:-$(env_value POSTGRES_USER)}"
POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-$(env_value POSTGRES_PASSWORD)}"

POSTGRES_DB="${POSTGRES_DB:-mototracker}"
POSTGRES_USER="${POSTGRES_USER:-mototracker}"
POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-mototracker_change_me}"

compose() {
  docker compose --env-file "${ENV_FILE}" -f "${COMPOSE_FILE}" "$@"
}

require_docker() {
  if ! command -v docker >/dev/null 2>&1; then
    echo "Docker nao encontrado. Instale Docker na VM antes de continuar." >&2
    exit 1
  fi

  docker compose version >/dev/null
}

wait_for_db() {
  echo "[db] aguardando Postgres ficar pronto..."

  for _ in $(seq 1 60); do
    if compose exec -T db pg_isready -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" >/dev/null 2>&1; then
      echo "[db] Postgres pronto."
      return 0
    fi
    sleep 2
  done

  echo "Postgres nao ficou pronto a tempo." >&2
  exit 1
}

latest_dump() {
  find "${BACKUP_DIR}" -maxdepth 1 -type f -name '*.dump' -print 2>/dev/null | sort | tail -n 1
}

backup_railway() {
  if [ -z "${RAILWAY_DATABASE_URL:-}" ]; then
    echo "Defina RAILWAY_DATABASE_URL com a URL publica do Postgres da Railway." >&2
    exit 1
  fi

  mkdir -p "${BACKUP_DIR}"
  chmod 700 "${BACKUP_DIR}"

  local dump_name="${1:-mototracker_railway_$(date -u +%Y%m%d_%H%M%S).dump}"
  local dump_path="${BACKUP_DIR}/${dump_name}"

  echo "[backup] gerando ${dump_path} a partir da Railway..."
  compose run --rm -e RAILWAY_DATABASE_URL db-tools \
    "pg_dump --format=custom --no-owner --no-privileges \"\$RAILWAY_DATABASE_URL\" -f \"/backups/${dump_name}\""

  echo "[backup] validando catalogo do dump..."
  compose run --rm db-tools "pg_restore -l \"/backups/${dump_name}\" | head -20"

  echo "[backup] pronto: ${dump_path}"
  LAST_BACKUP_FILE="${dump_path}"
}

restore_to_vultr_db() {
  local dump_path="${1:-}"

  if [ -z "${dump_path}" ]; then
    dump_path="$(latest_dump)"
  fi

  if [ -z "${dump_path}" ] || [ ! -f "${dump_path}" ]; then
    echo "Arquivo .dump nao encontrado. Informe o caminho ou rode o backup primeiro." >&2
    exit 1
  fi

  if [ "${I_UNDERSTAND_TARGET_DB_WILL_BE_REPLACED:-}" != "yes" ]; then
    echo "Este restore substitui objetos no banco Postgres da VM." >&2
    echo "Rode novamente com I_UNDERSTAND_TARGET_DB_WILL_BE_REPLACED=yes para confirmar." >&2
    exit 1
  fi

  compose up -d db
  wait_for_db

  echo "[restore] restaurando ${dump_path} no Postgres da VM..."
  compose exec -T -e PGPASSWORD="${POSTGRES_PASSWORD}" db \
    pg_restore \
      --clean \
      --if-exists \
      --no-owner \
      --no-privileges \
      -h 127.0.0.1 \
      -U "${POSTGRES_USER}" \
      -d "${POSTGRES_DB}" < "${dump_path}"

  echo "[restore] concluido."
}

check_vultr_db() {
  compose up -d db
  wait_for_db

  compose exec -T -e PGPASSWORD="${POSTGRES_PASSWORD}" db \
    psql -h 127.0.0.1 -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" <<'SQL'
select current_database() as database, current_user as user;
select * from alembic_version;
select schemaname, relname as table_name, n_live_tup::bigint as estimated_rows
from pg_stat_user_tables
order by relname;
SQL
}

usage() {
  cat <<'USAGE'
Uso:
  bash deploy/railway_to_vultr_postgres.sh backup [nome.dump]
  I_UNDERSTAND_TARGET_DB_WILL_BE_REPLACED=yes bash deploy/railway_to_vultr_postgres.sh restore [backups/arquivo.dump]
  I_UNDERSTAND_TARGET_DB_WILL_BE_REPLACED=yes bash deploy/railway_to_vultr_postgres.sh backup-and-restore
  bash deploy/railway_to_vultr_postgres.sh check

Variaveis:
  RAILWAY_DATABASE_URL    URL publica do Postgres atual na Railway, exigida para backup.
  ENV_FILE                Padrao: .env.vultr
  COMPOSE_FILE            Padrao: docker-compose.vultr.yml
  BACKUP_DIR              Padrao: backups
USAGE
}

main() {
  require_docker

  local command="${1:-}"
  shift || true

  case "${command}" in
    backup)
      backup_railway "${1:-}"
      ;;
    restore)
      restore_to_vultr_db "${1:-}"
      check_vultr_db
      ;;
    backup-and-restore)
      backup_railway
      restore_to_vultr_db "${LAST_BACKUP_FILE}"
      check_vultr_db
      ;;
    check)
      check_vultr_db
      ;;
    *)
      usage
      exit 1
      ;;
  esac
}

main "$@"
