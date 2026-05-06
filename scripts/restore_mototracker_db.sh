#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="${REPO_ROOT:-/opt/mototracker}"
ENV_FILE="${ENV_FILE:-${REPO_ROOT}/.env.vultr}"
COMPOSE_FILE="${COMPOSE_FILE:-${REPO_ROOT}/docker-compose.vultr.yml}"
BACKUP_PATH="${1:-}"

compose() {
  docker compose -f "${COMPOSE_FILE}" --env-file "${ENV_FILE}" "$@"
}

if [ -z "${BACKUP_PATH}" ]; then
  echo "Uso: scripts/restore_mototracker_db.sh /opt/mototracker/backups/arquivo.dump" >&2
  exit 2
fi

if [ ! -f "${BACKUP_PATH}" ]; then
  echo "Backup nao encontrado: ${BACKUP_PATH}" >&2
  exit 2
fi

if [ "${I_UNDERSTAND_TARGET_DB_WILL_BE_REPLACED:-}" != "yes" ]; then
  echo "Este restore substitui o banco atual. Rode com I_UNDERSTAND_TARGET_DB_WILL_BE_REPLACED=yes." >&2
  exit 3
fi

case "${BACKUP_PATH}" in
  "${REPO_ROOT}/backups/"*) ;;
  *)
    echo "Por seguranca, coloque o dump em ${REPO_ROOT}/backups antes de restaurar." >&2
    exit 4
    ;;
esac

dump_name="$(basename "${BACKUP_PATH}")"

echo "[restore] parando processos que escrevem no banco..."
compose stop web worker beat

echo "[restore] recriando schema public..."
compose exec -T db sh -lc '
  psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
    -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"
'

echo "[restore] aplicando dump ${dump_name}..."
compose exec -T db sh -lc "
  pg_restore \
    --clean \
    --if-exists \
    --no-owner \
    --no-privileges \
    -U \"\$POSTGRES_USER\" \
    -d \"\$POSTGRES_DB\" \
    \"/backups/${dump_name}\"
"

echo "[restore] subindo stack..."
compose up -d
compose exec -T web flask --app app.py db upgrade || true

echo "[restore] restore concluido."
