# 🏍️ Moto Tracker — Checkpoint Completo
**Data:** 01/03/2026  
**Versão:** v14  
**Deploy:** Railway → mototracker.up.railway.app

---

## 📁 Estrutura do Projeto

```
moto_tracker/
├── app.py                  # Servidor Flask principal
├── models.py               # Modelos do banco de dados
├── requirements.txt        # Dependências Python
├── Procfile                # Comando de start (gunicorn)
├── nixpacks.toml           # Config build Railway (libpq)
├── .env.example            # Variáveis de ambiente de exemplo
├── CHECKPOINT.md           # Este arquivo
│
├── routes/
│   ├── __init__.py
│   ├── entries.py          # API registros de corridas
│   ├── parts.py            # API peças de manutenção
│   └── gastos.py           # API abastecimentos
│
├── templates/
│   ├── index.html          # App principal (SPA)
│   ├── login.html          # Tela de login
│   ├── register.html       # Tela de cadastro
│   ├── forgot.html         # Recuperar senha
│   ├── reset_password.html # Redefinir senha
│   └── admin.html          # Painel admin
│
└── static/
    ├── app.js              # Lógica frontend completa
    └── style.css           # Estilos (dark/light theme)
```

---

## 🗄️ Banco de Dados (PostgreSQL)

### Tabelas
| Tabela | Descrição |
|--------|-----------|
| `users` | Usuários cadastrados |
| `entries` | Registros diários de corridas |
| `parts` | Peças monitoradas |
| `trocas` | Histórico de trocas de peças |
| `gastos` | Abastecimentos de gasolina |

### Modelo User
```python
id, email, name, password_hash, google_id, is_admin, created_at
```

### Modelo Entry
```python
id, user_id, date, valor, km, trip, created_at
```

### Modelo Part
```python
id, user_id, name, base_km, interval, warn_pct, added_date, created_at
```

### Modelo Troca
```python
id, part_id, date, km
```

### Modelo Gasto
```python
id, user_id, date, valor, litros, km, created_at
```

---

## 🔐 Autenticação

- **Email + senha** — cadastro em `/register`, login em `/login`
- **Google OAuth** — via Authlib, callback em `/login/google/callback`
- **Recuperação de senha** — `/forgot` gera link, `/reset/<token>` redefine
- **Admin fixo** — definido pela variável `ADMIN_EMAIL`
- **Separação de dados** — cada usuário vê só os próprios registros
- **ProxyFix** — garante HTTPS correto no Railway

---

## 🌐 Variáveis de Ambiente (Railway)

| Variável | Descrição |
|----------|-----------|
| `SECRET_KEY` | Chave secreta Flask |
| `DATABASE_URL` | Injetada automaticamente pelo PostgreSQL |
| `GOOGLE_CLIENT_ID` | ID do app Google OAuth |
| `GOOGLE_CLIENT_SECRET` | Secret do app Google OAuth |
| `ADMIN_EMAIL` | Email do usuário admin (serramateus1@gmail.com) |
| `FLASK_ENV` | `production` |

---

## 🔌 API Endpoints

### Autenticação
| Método | Rota | Descrição |
|--------|------|-----------|
| GET/POST | `/login` | Login email+senha |
| GET/POST | `/register` | Cadastro |
| GET | `/login/google` | Iniciar OAuth Google |
| GET | `/login/google/callback` | Callback OAuth |
| GET | `/logout` | Sair |
| GET/POST | `/forgot` | Solicitar reset de senha |
| GET/POST | `/reset/<token>` | Redefinir senha |

### App
| Método | Rota | Descrição |
|--------|------|-----------|
| GET | `/` | Tela principal |
| GET | `/admin` | Painel admin |
| GET | `/api/me` | Dados do usuário logado |

### Entries (corridas)
| Método | Rota | Descrição |
|--------|------|-----------|
| GET | `/api/entries` | Listar registros |
| POST | `/api/entries` | Criar registro |
| DELETE | `/api/entries/<id>` | Deletar registro |

### Parts (manutenção)
| Método | Rota | Descrição |
|--------|------|-----------|
| GET | `/api/parts` | Listar peças |
| POST | `/api/parts` | Criar peça |
| PUT | `/api/parts/<id>` | Editar peça |
| DELETE | `/api/parts/<id>` | Deletar peça |
| POST | `/api/parts/<id>/troca` | Registrar troca |

### Gastos (gasolina)
| Método | Rota | Descrição |
|--------|------|-----------|
| GET | `/api/gastos` | Listar abastecimentos |
| POST | `/api/gastos` | Criar abastecimento |
| DELETE | `/api/gastos/<id>` | Deletar abastecimento |

---

## 🎨 Interface

### Telas
- **Login** — email+senha + botão Google + link esqueci senha
- **Cadastro** — nome, email, senha
- **Recuperar senha** — digita email, gera link
- **Redefinir senha** — nova senha + confirmação
- **App principal** — SPA com 5 abas na nav inferior
- **Admin** — lista de usuários com stats

### Abas do App
1. 🏠 **Início** — resumo do dia e semana + alertas + últimos registros
2. 📊 **Relatórios** — diário/semanal/mensal com gráficos de barras
3. ➕ **Registrar** — formulário + histórico completo
4. 🔧 **Manutenção** — peças com barra de progresso + alertas
5. ⛽ **Gastos** — abastecimentos com cálculo de consumo km/L

### Funcionalidades de UI
- ☰ Menu lateral com nome, email, badge Admin, link admin, logout
- 🌙/☀️ Toggle dark/light theme (salvo no localStorage)
- Zoom bloqueado (`user-scalable=no`)
- Inputs numéricos com `inputmode=numeric/decimal`
- Modais próprios (sem window.confirm/prompt — bloqueados em iframe)
- Swipe para fechar sidebar no celular

---

## 📦 Dependências (requirements.txt)

```
flask==3.0.3
flask-sqlalchemy==3.1.1
psycopg[binary]==3.2.3      # psycopg3 — compatível com Python 3.13
gunicorn==22.0.0
python-dotenv==1.0.1
authlib==1.3.1
requests==2.31.0
werkzeug==3.0.3
```

---

## 🚀 Deploy Railway

### Comando de start (Procfile)
```
web: gunicorn app:app --bind 0.0.0.0:$PORT
```

### nixpacks.toml
```toml
[phases.setup]
nixPkgs = ["libpq"]
```

### Google OAuth — URI autorizada
```
https://mototracker.up.railway.app/login/google/callback
```

---

## ✅ Status das Funcionalidades

| Funcionalidade | Status |
|----------------|--------|
| Login email+senha | ✅ |
| Login Google OAuth | ✅ |
| Cadastro | ✅ |
| Recuperação de senha | ✅ (sem email, link na tela) |
| Separação de dados por usuário | ✅ |
| Admin fixo por email | ✅ |
| Painel admin com lista de usuários | ✅ |
| Registrar corridas | ✅ |
| Relatórios diário/semanal/mensal | ✅ |
| Manutenção com alertas | ✅ |
| Gastos de gasolina + km/L | ✅ |
| Dark/light theme | ✅ |
| Menu lateral (sidebar) | ✅ |
| Inputs numéricos no celular | ✅ |
| Zoom bloqueado | ✅ |
| PostgreSQL permanente | ✅ |

---

## 🔜 Pendente / Melhorias Futuras

- Envio real de email para recuperação de senha (ex: SendGrid)
- Perfil do usuário (editar nome/foto)
- Exportar dados em PDF/Excel
