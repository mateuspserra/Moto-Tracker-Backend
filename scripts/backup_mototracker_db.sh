#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="${REPO_ROOT:-/opt/mototracker}"
ENV_FILE="${ENV_FILE:-${REPO_ROOT}/.env.vultr}"
COMPOSE_FILE="${COMPOSE_FILE:-${REPO_ROOT}/docker-compose.vultr.yml}"
BACKUP_DIR="${BACKUP_DIR:-${REPO_ROOT}/backups}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
REMOTE_RETENTION_DAYS="${REMOTE_RETENTION_DAYS:-45}"
REMOTE_NAME="${BACKUP_REMOTE:-}"
ENCRYPTION_PASSPHRASE_FILE="${BACKUP_ENCRYPTION_PASSPHRASE_FILE:-}"

timestamp="$(date -u +%Y%m%d_%H%M%S)"
dump_name="mototracker_${timestamp}.dump"
sha_name="${dump_name}.sha256"
remote_payload="${dump_name}"

compose() {
  docker compose -f "${COMPOSE_FILE}" --env-file "${ENV_FILE}" "$@"
}

log() {
  printf '[%s] %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"
}

if [ ! -f "${COMPOSE_FILE}" ]; then
  echo "Compose file nao encontrado: ${COMPOSE_FILE}" >&2
  exit 2
fi

mkdir -p "${BACKUP_DIR}"
cd "${REPO_ROOT}"

log "iniciando backup do PostgreSQL em ${BACKUP_DIR}/${dump_name}"

compose exec -T db sh -lc '
  pg_dump \
    --format=custom \
    --no-owner \
    --no-privileges \
    -U "$POSTGRES_USER" \
    -d "$POSTGRES_DB"
' > "${BACKUP_DIR}/${dump_name}"

sha256sum "${BACKUP_DIR}/${dump_name}" > "${BACKUP_DIR}/${sha_name}"
log "dump criado e checksum gerado"

if [ -n "${ENCRYPTION_PASSPHRASE_FILE}" ] && [ -f "${ENCRYPTION_PASSPHRASE_FILE}" ]; then
  encrypted_name="${dump_name}.enc"
  openssl enc -aes-256-cbc -salt -pbkdf2 -iter 200000 \
    -pass "file:${ENCRYPTION_PASSPHRASE_FILE}" \
    -in "${BACKUP_DIR}/${dump_name}" \
    -out "${BACKUP_DIR}/${encrypted_name}"
  sha256sum "${BACKUP_DIR}/${encrypted_name}" > "${BACKUP_DIR}/${encrypted_name}.sha256"
  remote_payload="${encrypted_name}"
  log "copia criptografada criada para envio remoto"
fi

find "${BACKUP_DIR}" -maxdepth 1 -type f -name 'mototracker_*.dump' -mtime +"${RETENTION_DAYS}" -delete
find "${BACKUP_DIR}" -maxdepth 1 -type f -name 'mototracker_*.dump.sha256' -mtime +"${RETENTION_DAYS}" -delete
find "${BACKUP_DIR}" -maxdepth 1 -type f -name 'mototracker_*.dump.enc' -mtime +"${RETENTION_DAYS}" -delete
find "${BACKUP_DIR}" -maxdepth 1 -type f -name 'mototracker_*.dump.enc.sha256' -mtime +"${RETENTION_DAYS}" -delete

if [ -n "${REMOTE_NAME}" ]; then
  if ! command -v rclone >/dev/null 2>&1; then
    echo "BACKUP_REMOTE foi definido, mas rclone nao esta instalado." >&2
    exit 3
  fi

  remote_path="${REMOTE_NAME%/}/$(date -u +%Y/%m/%d)"
  log "enviando backup para remoto rclone"
  rclone copy "${BACKUP_DIR}/${remote_payload}" "${remote_path}" --checksum
  rclone copy "${BACKUP_DIR}/${remote_payload}.sha256" "${remote_path}" --checksum

  # Mantem o remoto enxuto quando o provider suporta delete.
  rclone delete "${REMOTE_NAME%/}" --min-age "${REMOTE_RETENTION_DAYS}d" --include 'mototracker_*.dump*' || true
fi

log "backup finalizado: ${dump_name}"
