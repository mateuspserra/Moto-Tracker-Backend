# Migracao Railway para Neon

> Historico: este documento nao descreve a operacao atual. A producao atual roda na VM Vultr em `https://mateusserradev.ddns.net`; Neon/Railway aparecem aqui apenas como referencia de uma estrategia antiga de migracao.

## Objetivo

Este documento descreve o roteiro operacional para migrar o banco PostgreSQL atual do Railway para o Neon sem perder dados e sem prender o banco de producao a uma VM.

A VM AWS devera rodar futuramente a API, workers e processos de background. O banco PostgreSQL deve ficar no Neon, e o Redis deve ficar em um servico externo.

## Aviso de seguranca

Nao apague, pause, resete ou desligue o banco Railway antes de concluir backup, restore, validacao completa no Neon e teste da aplicacao.

Mantenha o Railway ativo por alguns dias apos a virada para permitir rollback. O backup inicial pode ficar defasado se usuarios continuarem usando o app, entao faca tambem um backup final na janela de virada.

Nunca registre valores reais de `DATABASE_URL`, tokens, senhas ou secrets neste arquivo.

## Variaveis para coletar no Railway

Colete as variaveis da API, worker e beat, confirmando que os tres processos usam o mesmo banco e o mesmo Redis.

- `DATABASE_URL`
- `REDIS_URL`
- `SECRET_KEY`
- `JWT_SECRET_KEY`
- `JWT_SECRET_KEY_PREVIOUS`
- `JWT_SECRET_KEY_FALLBACKS`
- `FLASK_ENV`
- `RAILWAY_ENVIRONMENT`
- `PORT`
- `ADMIN_EMAIL`
- `ADMIN_PANEL_LOGIN`
- `ADMIN_PANEL_ACCESS_KEY`
- `ADMIN_PANEL_PASSWORD`
- `ADMIN_PANEL_NAME`
- `EMAIL_PROVIDER`
- `EMAIL_FROM`
- `EMAIL_FROM_ADDRESS`
- `EMAIL_FROM_NAME`
- `RESEND_API_KEY`
- `BREVO_API_KEY`
- `BRAVE_API_KEY`
- `MP_ACCESS_TOKEN`
- `MP_WEBHOOK_SECRET`
- `MP_SANDBOX`
- `GOOGLE_ANDROID_CLIENT_ID_PROD`
- `GOOGLE_ANDROID_CLIENT_ID_PREVIEW`
- `GOOGLE_WEB_CLIENT_ID`
- `GOOGLE_PLAY_PACKAGE_NAME`
- `GOOGLE_PLAY_SUBSCRIPTION_SKUS`
- `GOOGLE_PLAY_SERVICE_ACCOUNT_JSON`
- `GOOGLE_PLAY_SERVICE_ACCOUNT_FILE`
- `SENTRY_DSN`
- `INLINE_BACKGROUND_JOBS`
- `INLINE_EXPIRY_SWEEP`
- `EXPIRY_SWEEP_INTERVAL_SECONDS`
- `APP_PROCESS_ROLE`
- comandos atuais da API, worker e beat
- ambiente atual, branch, commit em producao e healthchecks configurados

## Recursos para criar no Neon

- Projeto Neon dedicado ao MotoTracker.
- Banco PostgreSQL dedicado.
- Usuario/role especifico para a aplicacao.
- Connection string direct/unpooled para backup, restore e migrations.
- Connection string com `sslmode=require`.
- Opcionalmente, connection string pooled para uso da aplicacao depois dos testes.

Use a URL direct/unpooled no `pg_restore`. Evite usar URL pooled para restore e migrations.

## Backup inicial do Railway

Execute o backup em uma maquina confiavel com cliente PostgreSQL instalado. Pode ser computador local, VM temporaria ou futura VM AWS.

Instalar cliente PostgreSQL no Ubuntu/Debian, se necessario:

```bash
sudo apt update
sudo apt install postgresql-client
```

Exportar a URL temporariamente:

```bash
export RAILWAY_DATABASE_URL="postgresql://USUARIO:SENHA@HOST:PORTA/BANCO"
```

Gerar o backup em formato custom:

```bash
pg_dump -Fc "$RAILWAY_DATABASE_URL" > mototracker_railway_backup.dump
```

Validar se o arquivo foi criado:

```bash
ls -lh mototracker_railway_backup.dump
pg_restore -l mototracker_railway_backup.dump | head
```

Guarde uma copia segura do arquivo `.dump` em local privado e com acesso restrito.

## Restore de teste no Neon

Exportar a connection string direct/unpooled do Neon:

```bash
export NEON_DATABASE_URL="postgresql://USUARIO:SENHA@HOST/BANCO?sslmode=require"
```

Restaurar no banco Neon de teste:

```bash
pg_restore \
  --clean \
  --if-exists \
  --no-owner \
  --no-privileges \
  -d "$NEON_DATABASE_URL" \
  mototracker_railway_backup.dump
```

Validar tabelas e versao das migrations:

```bash
psql "$NEON_DATABASE_URL" -c "\dt"
psql "$NEON_DATABASE_URL" -c "select * from alembic_version;"
```

Nao rode migrations destrutivas sem backup recente e validado.

## Validacao SQL de contagens

Rode os comandos no Railway antes da migracao e no Neon apos o restore. As contagens devem bater, considerando a janela entre backup inicial e novos dados gravados.

```sql
select count(*) from users;
select count(*) from entries;
select count(*) from gastos;
select count(*) from parts;
select count(*) from maintenance_logs;
select count(*) from goals;
select count(*) from subscriptions;
select count(*) from device_trials;
select count(*) from admin_logs;
select count(*) from app_config;
select count(*) from waitlist;
select count(*) from coupons;
select count(*) from email_campaigns;
select count(*) from support_tickets;
select count(*) from ticket_messages;
```

## Checklist de teste do backend com Neon

Crie um ambiente separado do backend apontando `DATABASE_URL` para o Neon. Mantenha o Railway como producao oficial durante os testes.

- API sobe sem erro.
- Worker Celery sobe sem erro.
- Beat/agendador sobe sem erro.
- `/health` responde com sucesso.
- `/api/readiness` valida banco e Redis.
- Login com usuario existente funciona.
- Criacao e listagem de corridas funcionam.
- Gastos e ganhos funcionam.
- Pecas e manutencoes funcionam.
- Painel admin funciona.
- Assinaturas e expiracao funcionam.
- Tarefas em background sao processadas.
- Logs nao mostram erro de SQL, JWT, Redis, Celery ou migrations.

## Plano de virada final

1. Avisar usuarios ou pausar uso, se possivel.
2. Fazer backup final do Railway.
3. Restaurar o backup final no Neon.
4. Validar tabelas, contagens e `alembic_version`.
5. Trocar `DATABASE_URL` da API para o Neon.
6. Trocar `DATABASE_URL` do worker para o Neon.
7. Trocar `DATABASE_URL` do beat para o Neon.
8. Confirmar que `REDIS_URL` externo esta igual nos processos.
9. Reiniciar API, worker e beat.
10. Validar `/health` e `/api/readiness`.
11. Criar um dado novo controlado e confirmar que foi gravado no Neon.
12. Monitorar logs e metricas.
13. Manter Railway ativo para rollback.

## Plano de rollback

Se a migracao apresentar erro critico:

1. Voltar `DATABASE_URL` da API para o Railway.
2. Voltar `DATABASE_URL` do worker para o Railway.
3. Voltar `DATABASE_URL` do beat para o Railway.
4. Reiniciar API, worker e beat.
5. Confirmar que leituras e escritas voltaram ao Railway.
6. Manter o Neon para investigacao sem afetar producao.

Nao desligue Railway imediatamente apos a virada. Mantenha a URL antiga guardada em local seguro.

## Checklist anti-perda de dados

- Variaveis atuais do Railway coletadas.
- API, worker e beat conferidos separadamente.
- `DATABASE_URL` antiga salva com seguranca.
- Projeto Neon criado.
- Banco Neon criado.
- Usuario Neon criado.
- URL direct/unpooled Neon separada.
- `sslmode=require` confirmado.
- Backup inicial Railway gerado.
- Arquivo `.dump` validado com `pg_restore -l`.
- Copia segura do `.dump` armazenada.
- Restore de teste no Neon concluido.
- Contagens principais comparadas.
- `alembic_version` conferida.
- Backend de teste apontado para Neon.
- API testada com Neon.
- Worker testado com Neon.
- Beat testado com Neon.
- Backup final feito na janela de virada.
- Restore final concluido.
- API, worker e beat apontando para Neon.
- Dados novos confirmados no Neon.
- Logs monitorados.
- Railway mantido ativo por alguns dias.
