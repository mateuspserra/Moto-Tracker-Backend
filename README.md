# MotoTracker — Backend

API REST em Flask com autenticação JWT para o app MotoTracker Android.

---

## 🚀 Deploy no Railway (passo a passo)

### 1. Criar conta e instalar Railway CLI

Acesse https://railway.app e crie uma conta gratuita.

Instale o CLI:
```bash
npm install -g @railway/cli
```

### 2. Fazer login no Railway

```bash
railway login
```

### 3. Subir o projeto para o GitHub

O Railway faz deploy direto do GitHub. Crie um repositório e suba os arquivos:

```bash
git init
git add .
git commit -m "primeiro commit"
git remote add origin https://github.com/SEU_USUARIO/mototracker-backend.git
git push -u origin main
```

### 4. Criar o projeto no Railway

1. Acesse https://railway.app/new
2. Clique em **"Deploy from GitHub repo"**
3. Selecione o repositório `mototracker-backend`
4. Railway vai detectar automaticamente que é um app Python/Flask

### 5. Adicionar banco de dados PostgreSQL

1. No painel do projeto, clique em **"+ New"**
2. Selecione **"Database" → "PostgreSQL"**
3. O Railway vai adicionar a variável `DATABASE_URL` automaticamente ✅

### 6. Configurar variáveis de ambiente

Vá em **Settings → Variables** e adicione:

| Variável        | Valor                              |
|-----------------|------------------------------------|
| `SECRET_KEY`    | (gere uma string aleatória longa)  |
| `JWT_SECRET_KEY`| (gere outra string aleatória longa)|
| `ADMIN_EMAIL`   | seu@email.com                      |
| `TRIAL_DAYS`    | 7                                  |
| `EMAIL_PROVIDER`| `resend` ou `brave`                |
| `RESEND_API_KEY`| chave API (se `EMAIL_PROVIDER=resend`) |
| `BRAVE_API_KEY` | chave API Brave/Brevo (se `EMAIL_PROVIDER=brave`) |
| `EMAIL_FROM`    | Moto Tracker <seu-email@dominio.com> |

> Para gerar chaves seguras, rode no terminal:
> ```bash
> python3 -c "import secrets; print(secrets.token_hex(32))"
> ```

### 7. Pegar a URL do backend

Após o deploy concluir, vá em **Settings → Networking → Generate Domain**.

Você receberá uma URL no formato:
```
https://mototracker-backend-production.up.railway.app
```

### 8. Configurar a URL no app Android

No arquivo `frontend/src/api/client.js`, troque:
```js
const BASE_URL = 'https://SEU-NOVO-APP.railway.app';
```
por:
```js
const BASE_URL = 'https://mototracker-backend-production.up.railway.app';
```

---

## 🧪 Testar localmente

```bash
# Instalar dependências
pip install -r requirements.txt

# Criar arquivo .env (copie o .env.example e preencha)
cp .env.example .env

# Rodar servidor
python app.py
```

A API estará disponível em `http://localhost:5000`.

### Testar endpoints:

```bash
# Health check
curl http://localhost:5000/health

# Registrar usuário
curl -X POST http://localhost:5000/api/auth/register \
  -H "Content-Type: application/json" \
  -d '{"name":"João","email":"joao@email.com","password":"123456"}'

# Login
curl -X POST http://localhost:5000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"joao@email.com","password":"123456"}'
```

---

## 📋 Rotas disponíveis

| Método | Rota                         | Descrição                  |
|--------|------------------------------|----------------------------|
| GET    | `/health`                    | Health check               |
| POST   | `/api/auth/register`         | Cadastro                   |
| POST   | `/api/auth/login`            | Login (retorna JWT)        |
| GET    | `/api/me`                    | Dados do usuário logado    |
| GET    | `/api/summary`               | Resumo do mês              |
| GET    | `/api/entries`               | Listar registros de ganhos |
| POST   | `/api/entries`               | Criar registro             |
| DELETE | `/api/entries/:id`           | Deletar registro           |
| GET    | `/api/gastos`                | Listar gastos              |
| POST   | `/api/gastos`                | Criar gasto                |
| DELETE | `/api/gastos/:id`            | Deletar gasto              |
| GET    | `/api/parts`                 | Listar peças/manutenção    |
| POST   | `/api/parts`                 | Adicionar peça             |
| PUT    | `/api/parts/:id`             | Atualizar peça             |
| DELETE | `/api/parts/:id`             | Remover peça               |
| POST   | `/api/parts/:id/troca`       | Registrar troca de peça    |
