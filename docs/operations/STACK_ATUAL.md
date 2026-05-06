# Stack atual - mateusserra dev

Data de referencia: 2026-05-06.

Este documento descreve o estado operacional atual da VM Vultr. Nao registre secrets reais aqui.

## Dominio publico

- Dominio oficial: `mateusserradev.ddns.net`
- HTTPS: Nginx + Certbot
- API principal: `https://mateusserradev.ddns.net`
- Painel admin Moto Tracker: `https://mateusserradev.ddns.net/mtadmin/`
- Dashboard da VM: `https://mateusserradev.ddns.net/dashboard/`
- APK atual: `https://mateusserradev.ddns.net/download/latest`

## Runtime na VM

| Componente | Caminho | Exposicao | Observacao |
|---|---|---|---|
| Backend Moto Tracker | `/opt/mototracker` | `127.0.0.1:5000` via Nginx | Docker Compose |
| PostgreSQL | Docker service `db` | `127.0.0.1:5432` | volume Docker `mototracker_postgres_data` |
| Redis | Docker service `redis` | container interno | volume Docker `mototracker_redis_data` |
| Web/API | Docker service `web` | `127.0.0.1:5000` | Gunicorn |
| Worker | Docker service `worker` | interno | Celery worker |
| Beat | Docker service `beat` | interno | Celery beat |
| Painel admin | `/opt/mototracker-admin` | `/mtadmin/` | HTML estatico |
| APK builder | `/opt/apk-builder` | interno | usado para compilar APK |
| APK publico | `/opt/mototracker-static/mototracker.apk` | `/download/latest` | build Android atual |
| Dashboard VM | `/opt/mateusserra-dashboard` | `/dashboard/` | `mateus-dashboard.service` |
| Backups DB | `/opt/mototracker/backups` | nao publico | dumps locais |

## Servicos systemd importantes

```bash
systemctl status nginx
systemctl status docker
systemctl status mateus-dashboard.service
systemctl status mototracker-db-backup.timer
```

## Docker Compose

```bash
cd /opt/mototracker
docker compose -f docker-compose.vultr.yml --env-file .env.vultr ps
```

Servicos esperados:

- `mototracker-db-1`
- `mototracker-redis-1`
- `mototracker-web-1`
- `mototracker-worker-1`
- `mototracker-beat-1`

## Validacao rapida

```bash
curl -fsS https://mateusserradev.ddns.net/health
curl -fsS https://mateusserradev.ddns.net/api/readiness
curl -I https://mateusserradev.ddns.net/mtadmin/
curl -I https://mateusserradev.ddns.net/download/latest
curl -fsS https://mateusserradev.ddns.net/dashboard/api/ping
```

## Repositorios relacionados

| Repo/local | Uso |
|---|---|
| `Moto-Tracker-Backend` | API, Docker Compose, Nginx exemplo, backup, runbooks |
| `Moto-Tracker-Frontend-APK` | Aplicativo Android/Expo apontando para a VM |
| `MotoTracker_AdminPanel_Vercel` | Painel admin estatico, apesar do nome antigo |
| `MotoTracker-Site` | Site estatico e APK publico |
| `MateusSerra-Dev-Dashboard` | Dashboard operacional da VM |

## Cuidados

- `.env.vultr`, `.env` e arquivos de backup nao entram no Git.
- O banco de verdade esta no volume Docker do PostgreSQL. Se a VM for removida sem backup off-VM, os dados podem ser perdidos.
- Redis nao e fonte do historico principal; trate Redis como cache/fila.
