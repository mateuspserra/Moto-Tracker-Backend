# MotoTracker - Backend

API REST em Flask com autenticacao JWT para o app MotoTracker Android.

---

## Deploy no Render

### 1. Suba o projeto para o GitHub

```bash
git init
git add .
git commit -m "primeiro commit"
git remote add origin https://github.com/SEU_USUARIO/mototracker-backend.git
git push -u origin main
```

### 2. Crie o projeto no Render

1. Acesse https://render.com
2. Clique em `New > Blueprint`
3. Selecione o repositorio `mototracker-backend`
4. Confirme os servicos definidos em `render.yaml`

O blueprint cria:

- API web
- worker Celery
- Redis
- PostgreSQL

### 3. Configure variaveis de ambiente

O blueprint ja cria `DATABASE_URL`, `REDIS_URL`, `SECRET_KEY` e `JWT_SECRET_KEY`.
Adicione no painel do Render:

| Variavel | Valor |
|---|---|
| `ADMIN_EMAIL` | seu@email.com |
| `TRIAL_DAYS` | `7` |
| `EMAIL_PROVIDER` | `resend` ou `brevo` |
| `RESEND_API_KEY` | chave API (se `EMAIL_PROVIDER=resend`) |
| `BREVO_API_KEY` | chave API (se `EMAIL_PROVIDER=brevo`) |
| `EMAIL_FROM` | `Moto Tracker <seu-email@dominio.com>` |
| `APP_URL` | URL publica da API no Render |
| `MP_ACCESS_TOKEN` | token do Mercado Pago |
| `MP_WEBHOOK_SECRET` | segredo do webhook do Mercado Pago |

Para gerar chaves seguras:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

### 4. Pegue a URL do backend

A URL do servico web fica no formato:

```text
https://mototracker-api.onrender.com
```

### 5. Configure a URL no app Android

A URL base do backend fica em `MotoTracker_App_Android/app.json`:

```json
{
  "expo": {
    "extra": {
      "apiUrl": "https://SEU-BACKEND.onrender.com"
    }
  }
}
```

O app consome essa URL via `app.config.js` e `src/api/client.js`.

---

## Testar localmente

```bash
pip install -r requirements.txt
python app.py
```

A API ficara disponivel em `http://localhost:5000`.

### Endpoints de smoke

```bash
curl http://localhost:5000/health

curl -X POST http://localhost:5000/api/auth/register \
  -H "Content-Type: application/json" \
  -d "{\"name\":\"Joao\",\"email\":\"joao@email.com\",\"password\":\"12345678\"}"

curl -X POST http://localhost:5000/api/auth/login \
  -H "Content-Type: application/json" \
  -d "{\"email\":\"joao@email.com\",\"password\":\"12345678\"}"
```

---

## Rotas principais

- `GET /health`
- `POST /api/auth/register`
- `POST /api/auth/login`
- `GET /api/me`
- `GET /api/summary`
- `GET/POST /api/entries`
- `GET/POST /api/gastos`
- `GET/POST /api/parts`
- `GET /api/maintenance/alerts`
- `POST /api/subscription/create`
- `POST /api/subscription/pix`
- `POST /api/subscription/cancel`
