# Migracao do Moto Tracker da Railway para VM Vultr

> Historico: este roteiro foi usado durante a migracao inicial. A operacao atual roda na VM Vultr em `https://mateusserradev.ddns.net`; Railway nao deve ser usado como ambiente ativo.

Este roteiro mantem a Railway intacta ate a VM estar validada. A ideia e subir PostgreSQL, Redis, API, worker e beat na Vultr usando Docker Compose, restaurar uma copia do banco e so fazer a virada depois dos testes.

## 1. Preparar a VM

Use uma VM Ubuntu 22.04 ou 24.04. Instale Docker e Compose:

```bash
sudo apt update
sudo apt install -y ca-certificates curl git
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker "$USER"
```

Saia e entre de novo no SSH depois do `usermod`.

Clone ou envie este projeto para a VM:

```bash
git clone <URL_DO_REPO> Moto-Tracker-Backend
cd Moto-Tracker-Backend
```

## 2. Configurar variaveis

```bash
cp .env.vultr.example .env.vultr
nano .env.vultr
```

Preencha na `.env.vultr` as mesmas secrets da Railway: `SECRET_KEY`, `JWT_SECRET_KEY`, e-mails, Mercado Pago, Google Play, admin e Sentry. Nao coloque secrets reais em arquivo versionado.

O `docker-compose.vultr.yml` cria automaticamente:

- `DATABASE_URL=postgresql://...@db:5432/mototracker`
- `REDIS_URL=redis://redis:6379/0`

Use senha simples de URL para `POSTGRES_PASSWORD`, por exemplo letras, numeros, `_` e `-`.

## 3. Fazer restore de teste sem desligar Railway

Primeiro suba apenas Postgres e Redis na VM:

```bash
docker compose --env-file .env.vultr -f docker-compose.vultr.yml up -d db redis
```

Pegue a URL publica do PostgreSQL atual da Railway e exporte na VM:

```bash
export RAILWAY_DATABASE_URL='postgresql://USUARIO:SENHA@HOST:PORTA/BANCO'
```

Crie backup e restaure na VM:

```bash
I_UNDERSTAND_TARGET_DB_WILL_BE_REPLACED=yes \
  bash deploy/railway_to_vultr_postgres.sh backup-and-restore
```

Esse comando gera um arquivo em `backups/`, valida o dump, restaura no Postgres da VM e mostra `alembic_version` e estimativas de linhas das tabelas.

## 4. Subir o app na VM

```bash
docker compose --env-file .env.vultr -f docker-compose.vultr.yml up -d --build
docker compose --env-file .env.vultr -f docker-compose.vultr.yml ps
```

Validar:

```bash
curl http://127.0.0.1:5000/health
curl http://127.0.0.1:5000/api/readiness
```

Logs:

```bash
docker compose --env-file .env.vultr -f docker-compose.vultr.yml logs -f web
docker compose --env-file .env.vultr -f docker-compose.vultr.yml logs -f worker
docker compose --env-file .env.vultr -f docker-compose.vultr.yml logs -f beat
```

## 5. Publicar com Nginx

Com `APP_BIND=127.0.0.1`, o app fica exposto apenas localmente na VM. Use Nginx como proxy:

```bash
sudo apt install -y nginx certbot python3-certbot-nginx
sudo cp deploy/nginx-mototracker.conf.example /etc/nginx/sites-available/mototracker
sudo nano /etc/nginx/sites-available/mototracker
sudo ln -s /etc/nginx/sites-available/mototracker /etc/nginx/sites-enabled/mototracker
sudo nginx -t
sudo systemctl reload nginx
sudo certbot --nginx -d api.seudominio.com
```

Depois teste:

```bash
curl https://api.seudominio.com/health
curl https://api.seudominio.com/api/readiness
```

## 6. Virada final sem perder dados

O backup de teste fica defasado se usuarios continuam usando o app na Railway. Para a virada final:

1. Avise usuarios ou escolha uma janela curta.
2. Pare temporariamente API, worker e beat na Railway, ou coloque o app em modo manutencao para impedir novas escritas.
3. Rode novamente o backup e restore final:

```bash
export RAILWAY_DATABASE_URL='postgresql://USUARIO:SENHA@HOST:PORTA/BANCO'
I_UNDERSTAND_TARGET_DB_WILL_BE_REPLACED=yes \
  bash deploy/railway_to_vultr_postgres.sh backup-and-restore
```

4. Suba/reinicie a stack na VM:

```bash
docker compose --env-file .env.vultr -f docker-compose.vultr.yml up -d --build
```

5. Valide login, painel admin, entradas, gastos, pecas, manutencoes, assinaturas e envio de e-mail.
6. Aponte o DNS do dominio da API para a Vultr.
7. Mantenha a Railway ligada por alguns dias para rollback.

## Rollback

Se algo der errado depois da virada, volte o DNS/variaveis para a Railway e religue os processos Railway. Nao apague o banco antigo ate ter certeza de que a VM esta estavel e gravando dados novos corretamente.
