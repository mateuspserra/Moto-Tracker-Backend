# Redeploy mensal para uma nova VM

Este roteiro assume uma VM Ubuntu 24.04 limpa e o dominio `mateusserradev.ddns.net`.

Objetivo: recriar a stack em uma VM nova, restaurar o banco do Moto Tracker e virar o DNS com a menor janela possivel.

## 1. Antes da troca

Na VM atual:

```bash
cd /opt/mototracker
bash scripts/backup_mototracker_db.sh
ls -lh backups | tail
curl -fsS http://127.0.0.1:5000/api/readiness
```

Copie o ultimo dump para um lugar fora da VM atual antes de destruir qualquer coisa.

Se `rclone` estiver configurado:

```bash
rclone lsf mototracker-vultr:mototracker-db-backups --recursive | tail
```

## 2. Preparar a VM nova

```bash
apt-get update
apt-get install -y \
  git curl rsync nginx ufw ca-certificates \
  python3 python3-venv python3-pip \
  nodejs npm openssl
```

Instale Docker:

```bash
curl -fsSL https://get.docker.com | sh
systemctl enable --now docker
```

Configure firewall basico:

```bash
ufw allow OpenSSH
ufw allow 80/tcp
ufw allow 443/tcp
ufw --force enable
```

## 3. Clonar e configurar backend

```bash
git clone https://github.com/mateuspserra/Moto-Tracker-Backend /opt/mototracker
cd /opt/mototracker
cp .env.vultr.example .env.vultr
```

Edite `/opt/mototracker/.env.vultr` com os valores reais:

- `POSTGRES_PASSWORD`
- `SECRET_KEY`
- `JWT_SECRET_KEY`
- e-mail/provider
- Mercado Pago
- Google Play
- admin
- GitHub/EAS se for usar build pelo painel
- `APP_URL=https://mateusserradev.ddns.net`

Nao copie secrets para docs nem commit.

Suba a stack:

```bash
docker compose -f docker-compose.vultr.yml --env-file .env.vultr up -d --build
docker compose -f docker-compose.vultr.yml --env-file .env.vultr ps
```

## 4. Restaurar banco

Copie o dump para:

```text
/opt/mototracker/backups/
```

Restaure:

```bash
cd /opt/mototracker
I_UNDERSTAND_TARGET_DB_WILL_BE_REPLACED=yes \
  bash scripts/restore_mototracker_db.sh /opt/mototracker/backups/NOME_DO_DUMP.dump
```

Valide contagens:

```bash
docker compose -f docker-compose.vultr.yml --env-file .env.vultr exec -T db \
  psql -U mototracker -d mototracker -c "select count(*) from users;"
curl -fsS http://127.0.0.1:5000/api/readiness
```

## 5. Painel admin e APK

```bash
mkdir -p /opt/mototracker-admin /opt/mototracker-static
```

Copie o `index.html` do repo do painel para `/opt/mototracker-admin/index.html`.

Copie o APK atual para:

```text
/opt/mototracker-static/mototracker.apk
```

## 6. Dashboard da VM

```bash
git clone https://github.com/mateuspserra/MateusSerra-Dev-Dashboard /opt/mateusserra-dashboard
cd /opt/mateusserra-dashboard
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
```

Edite `/opt/mateusserra-dashboard/.env` com:

- `DASHBOARD_ACCESS_KEY`
- `DASHBOARD_SECRET_KEY`
- caminhos padrao de Moto Tracker

Instale systemd:

```bash
cp infra/systemd/mateus-dashboard.service /etc/systemd/system/mateus-dashboard.service
systemctl daemon-reload
systemctl enable --now mateus-dashboard.service
```

## 7. Nginx e HTTPS

Use o exemplo em:

```text
/opt/mototracker/deploy/nginx-mototracker.conf.example
```

Crie `/etc/nginx/sites-available/mototracker`, habilite em `sites-enabled` e valide:

```bash
nginx -t
systemctl reload nginx
```

Instale Certbot se necessario:

```bash
apt-get install -y certbot python3-certbot-nginx
certbot --nginx -d mateusserradev.ddns.net
```

## 8. Virada de DNS

No No-IP/DDNS, aponte `mateusserradev.ddns.net` para o IP da VM nova.

Depois valide de fora:

```bash
curl -fsS https://mateusserradev.ddns.net/health
curl -fsS https://mateusserradev.ddns.net/api/readiness
curl -I https://mateusserradev.ddns.net/mtadmin/
curl -I https://mateusserradev.ddns.net/download/latest
curl -fsS https://mateusserradev.ddns.net/dashboard/api/ping
```

## 9. Habilitar backups na VM nova

```bash
cp /opt/mototracker/deploy/systemd/mototracker-db-backup.service /etc/systemd/system/
cp /opt/mototracker/deploy/systemd/mototracker-db-backup.timer /etc/systemd/system/
cp /opt/mototracker/deploy/mototracker-backup.env.example /opt/mototracker-backup.env
systemctl daemon-reload
systemctl enable --now mototracker-db-backup.timer
systemctl start mototracker-db-backup.service
```

Confirme:

```bash
systemctl list-timers mototracker-db-backup.timer
ls -lh /opt/mototracker/backups | tail
```

## 10. So destruir a VM antiga depois

Antes de apagar a VM antiga:

- API nova esta respondendo.
- App/APK aponta para `mateusserradev.ddns.net`.
- Painel admin abre.
- Banco restaurado tem contagem de usuarios esperada.
- Backup local e off-VM estao funcionando.
- Ultimo dump foi testado com `pg_restore -l`.
