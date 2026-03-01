# 99 Moto Tracker — Flask

App de controle de corridas, gastos de gasolina e manutenção para motoboys.

---

## Rodar local (desenvolvimento)

```bash
# 1. Clone o projeto e entre na pasta
git clone https://github.com/seu-usuario/moto-tracker.git
cd moto-tracker

# 2. Crie o ambiente virtual
python -m venv venv
source venv/bin/activate        # Linux/macOS
venv\Scripts\activate           # Windows

# 3. Instale as dependências
pip install -r requirements.txt

# 4. Crie o arquivo .env
cp .env.example .env
# Edite .env e troque APP_PASSWORD e SECRET_KEY

# 5. Rode o servidor
python app.py
```

Acesse: http://localhost:5000

> Banco de dados: SQLite local (`dev.db`) — criado automaticamente.

---

## Deploy no Railway (online grátis)

### Passo 1 — Suba o código no GitHub

```bash
git init
git add .
git commit -m "primeiro commit"
git branch -M main
git remote add origin https://github.com/seu-usuario/moto-tracker.git
git push -u origin main
```

### Passo 2 — Crie o projeto no Railway

1. Acesse [railway.app](https://railway.app) e faça login com GitHub
2. **New Project → Deploy from GitHub repo**
3. Selecione o repositório `moto-tracker`
4. Railway detecta o `Procfile` e faz deploy automático

### Passo 3 — Adicione o banco PostgreSQL

1. No projeto Railway, clique em **+ New**
2. Selecione **Database → Add PostgreSQL**
3. A variável `DATABASE_URL` é injetada automaticamente ✅

### Passo 4 — Configure as variáveis de ambiente

No painel Railway: **Settings → Variables → Add Variable**

| Variável | Valor |
|---|---|
| `APP_PASSWORD` | sua senha de acesso |
| `SECRET_KEY` | string aleatória longa |
| `FLASK_ENV` | `production` |

### Passo 5 — Acesse o app

Railway gera uma URL pública automaticamente:
`https://moto-tracker-production.up.railway.app`

A cada `git push`, o deploy é feito automaticamente.

---

## Usar como app desktop (opcional)

```bash
pip install pywebview
python run_desktop.py
```

Abre o app em uma janela nativa no computador.
O servidor Flask roda em background.

---

## Estrutura do projeto

```
moto_tracker/
├── app.py              ← servidor Flask + autenticação
├── models.py           ← modelos do banco (Entry, Part, Troca, Gasto)
├── routes/
│   ├── entries.py      ← API de registros de corridas
│   ├── parts.py        ← API de peças (manutenção)
│   └── gastos.py       ← API de abastecimentos
├── templates/
│   ├── index.html      ← app completo (HTML)
│   └── login.html      ← tela de login
├── static/
│   ├── style.css       ← todo o CSS
│   └── app.js          ← toda a lógica (fetch substitui localStorage)
├── requirements.txt
├── Procfile            ← Railway/Heroku: como rodar
├── .env.example        ← modelo de variáveis de ambiente
├── .gitignore
└── run_desktop.py      ← abre como app desktop (pywebview)
```

---

## API resumida

| Método | Rota | Descrição |
|---|---|---|
| GET | `/api/entries` | Lista registros |
| POST | `/api/entries` | Novo registro |
| DELETE | `/api/entries/<id>` | Remove registro |
| GET | `/api/parts` | Lista peças |
| POST | `/api/parts` | Nova peça |
| PUT | `/api/parts/<id>` | Edita peça |
| DELETE | `/api/parts/<id>` | Remove peça |
| POST | `/api/parts/<id>/troca` | Registra troca |
| GET | `/api/gastos` | Lista abastecimentos |
| POST | `/api/gastos` | Novo abastecimento |
| DELETE | `/api/gastos/<id>` | Remove abastecimento |
