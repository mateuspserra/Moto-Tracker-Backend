# Backup e recuperacao do banco Moto Tracker

Problema real: se a VM for excluida de surpresa, o volume Docker do PostgreSQL tambem pode sumir. Backup dentro da propria VM ajuda em erro operacional, mas nao protege contra perda total da VM.

## Estrategia recomendada

Use uma estrategia 3-2-1:

1. **Local rapido:** `pg_dump` a cada 4 horas em `/opt/mototracker/backups`.
2. **Off-VM criptografado:** enviar copia para object storage externo via `rclone` (Vultr Object Storage, Cloudflare R2, Backblaze B2, S3 etc.).
3. **Snapshot da VM/volume:** snapshot automatico na Vultr para recuperar maquina inteira.

Isso funciona como um "RAID logico":

- a VM e o disco local sao uma copia quente;
- o object storage e a copia independente;
- o snapshot e uma copia da infraestrutura inteira.

RAID de disco tradicional nao resolve exclusao da VM nem erro humano. Para banco pequeno/medio, dumps frequentes + copia remota criptografada sao mais simples e restauraveis.

## O que ja existe

Script de backup:

```text
/opt/mototracker/scripts/backup_mototracker_db.sh
```

Timer systemd:

```text
mototracker-db-backup.timer
```

Frequencia padrao:

```text
00:17, 04:17, 08:17, 12:17, 16:17, 20:17 UTC
```

Retencao local padrao:

```text
14 dias
```

## Ativar backup local

```bash
cp /opt/mototracker/deploy/systemd/mototracker-db-backup.service /etc/systemd/system/
cp /opt/mototracker/deploy/systemd/mototracker-db-backup.timer /etc/systemd/system/
cp /opt/mototracker/deploy/mototracker-backup.env.example /opt/mototracker-backup.env
systemctl daemon-reload
systemctl enable --now mototracker-db-backup.timer
systemctl start mototracker-db-backup.service
```

Verificar:

```bash
systemctl status mototracker-db-backup.timer
systemctl status mototracker-db-backup.service
ls -lh /opt/mototracker/backups | tail
```

## Configurar backup off-VM com rclone

Instale:

```bash
apt-get install -y rclone
```

Configure um remoto:

```bash
rclone config
```

Exemplos de destino:

- Vultr Object Storage S3
- Cloudflare R2
- Backblaze B2
- AWS S3
- Google Drive

Crie uma chave de criptografia local:

```bash
openssl rand -base64 48 > /root/.mototracker-backup-passphrase
chmod 600 /root/.mototracker-backup-passphrase
```

Edite `/opt/mototracker-backup.env`:

```env
BACKUP_REMOTE=nome-do-remote:mototracker-db-backups
BACKUP_ENCRYPTION_PASSPHRASE_FILE=/root/.mototracker-backup-passphrase
RETENTION_DAYS=14
REMOTE_RETENTION_DAYS=45
```

Teste manual:

```bash
systemctl start mototracker-db-backup.service
journalctl -u mototracker-db-backup.service -n 80 --no-pager
rclone lsf nome-do-remote:mototracker-db-backups --recursive | tail
```

## Alternativa off-VM via GitHub Actions

O workflow `.github/workflows/vm-db-backup.yml` tambem esta pronto. Ele:

1. entra na VM por SSH;
2. executa `scripts/backup_mototracker_db.sh`;
3. baixa o dump mais recente;
4. criptografa com `BACKUP_ENCRYPTION_PASSPHRASE`;
5. salva artifact criptografado por 30 dias.

Para ativar, cadastre estes secrets no repo `Moto-Tracker-Backend`:

```text
VM_HOST=mateusserradev.ddns.net
VM_SSH_USER=root
VM_SSH_PRIVATE_KEY=<chave privada SSH autorizada na VM>
BACKUP_ENCRYPTION_PASSPHRASE=<frase forte guardada fora da VM>
```

Recomendado: gerar uma chave SSH exclusiva para o workflow e colocar apenas a chave publica em `/root/.ssh/authorized_keys` da VM.

Esse caminho nao substitui object storage, mas cria uma segunda copia off-VM sem depender da VM sobreviver para listar backups antigos.

## Restaurar backup local

Escolha um dump:

```bash
ls -lh /opt/mototracker/backups/*.dump | tail
```

Restaure:

```bash
cd /opt/mototracker
I_UNDERSTAND_TARGET_DB_WILL_BE_REPLACED=yes \
  bash scripts/restore_mototracker_db.sh /opt/mototracker/backups/NOME.dump
```

## Restaurar backup criptografado vindo do remoto

Baixe:

```bash
rclone copy nome-do-remote:mototracker-db-backups/2026/05/06/mototracker_YYYYMMDD_HHMMSS.dump.enc /opt/mototracker/backups/
```

Descriptografe:

```bash
openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 \
  -pass file:/root/.mototracker-backup-passphrase \
  -in /opt/mototracker/backups/mototracker_YYYYMMDD_HHMMSS.dump.enc \
  -out /opt/mototracker/backups/mototracker_YYYYMMDD_HHMMSS.dump
```

Restaure com o script normal.

## Teste mensal obrigatorio

Antes de trocar VM todo mes:

```bash
cd /opt/mototracker
bash scripts/backup_mototracker_db.sh
latest="$(ls -t backups/*.dump | head -1)"
docker compose -f docker-compose.vultr.yml --env-file .env.vultr run --rm db-tools \
  "pg_restore -l /${latest} | head"
```

Em uma VM nova ou container de teste, restaure o dump e confira:

```sql
select count(*) from users;
select count(*) from subscriptions;
```

## Evolucao para quase tempo real

Quando o banco crescer ou a perda aceitavel for menor que 4 horas, evoluir para WAL archiving:

- ferramenta recomendada: WAL-G;
- destino: S3/R2/Vultr Object Storage;
- `archive_mode=on`;
- backups base diarios;
- WAL enviado continuamente.

Isso reduz RPO de horas para minutos, mas exige mais operacao. Para o tamanho atual, o plano com `pg_dump` a cada 4 horas e copia off-VM criptografada e o melhor custo/beneficio.
