# MotoTracker Backend API

API REST para o aplicativo MotoTracker - controle de corridas e manutenções para motoboys.

## 🚀 Stack

- **Framework:** Flask 3.1
- **Database:** PostgreSQL (via SQLAlchemy)
- **Cache/Queue:** Redis + Celery
- **Auth:** JWT
- **Deploy:** Railway
- **Monitoring:** Sentry
- **Tests:** pytest

## 📋 Pré-requisitos

- Python 3.11+
- PostgreSQL 14+
- Redis 7+

## 🔧 Instalação Local

```bash
# Clone o repositório
git clone https://github.com/seu-usuario/mototracker-backend.git
cd mototracker-backend

# Crie ambiente virtual
python -m venv .venv
source .venv/bin/activate  # Linux/Mac
# ou
.venv\Scripts\activate  # Windows

# Instale dependências
pip install -r requirements.txt

# Configure variáveis de ambiente
cp .env.example .env
# Edite .env com suas credenciais

# Execute migrations
flask db upgrade

# Inicie o servidor
python app.py
```

## 🧪 Testes

```bash
# Executar todos os testes
pytest tests/ -v

# Com cobertura
pytest tests/ --cov=. --cov-report=html

# Teste específico
pytest tests/test_auth.py -v
```

## 📊 Monitoramento

### Sentry (Error Tracking)
1. Criar conta em https://sentry.io
2. Criar projeto Python/Flask
3. Adicionar `SENTRY_DSN` no `.env`

### Uptime Monitor
- GitHub Actions ping automático a cada 10 minutos
- Alternativa: UptimeRobot ou Cron-job.org

## 💾 Backup

Backup automático diário via GitHub Actions:
- Executa às 3h UTC (0h BRT)
- Retenção de 30 dias
- Armazenado em GitHub Artifacts

## 🌍 Ambientes

| Ambiente | Branch | URL |
|----------|--------|-----|
| Development | local | `http://localhost:5000` |
| Preview / Staging | `develop` | Configure um serviÃ§o Railway dedicado ou use `EXPO_PUBLIC_API_URL_PREVIEW` |
| Production | `main` | `https://mototrackerandroid.up.railway.app` |

## 📚 Documentação da API

### Autenticação

#### POST /api/auth/register
Registra novo usuário.

```json
{
  "email": "user@example.com",
  "password": "senha123456",
  "name": "Nome do Usuário",
  "device_id": "optional-device-id"
}
```

#### POST /api/auth/login
Faz login.

```json
{
  "email": "user@example.com",
  "password": "senha123456"
}
```

#### GET /api/me
Retorna dados do usuário autenticado.
Requer: `Authorization: Bearer <token>`

### Entradas (Corridas)

#### GET /api/entries
Lista entradas do usuário.

#### POST /api/entries
Cria nova entrada.

```json
{
  "date": "2026-04-06",
  "valor": 150.50,
  "trip": 80.5,
  "app": "iFood"
}
```

## 🔐 Segurança

- JWT com expiração de 30 dias
- Rate limiting via Redis (sliding window)
- CORS configurado para origens específicas
- Senhas hasheadas com bcrypt
- Filtro de dados sensíveis no Sentry

## 🚀 Deploy

### Railway

1. Conectar o repositório no Railway
2. Criar os serviços `web`, `worker` e `beat` a partir do mesmo repo
3. Usar os arquivos `/railway.web.toml`, `/railway.worker.toml` e `/railway.beat.toml`
4. Configurar as variáveis de ambiente compartilhadas
5. Habilitar deploy automático no push para `main`

### Variáveis de Ambiente Obrigatórias

```
DATABASE_URL=postgresql://...
REDIS_URL=redis://...
SECRET_KEY=...
JWT_SECRET_KEY=...
JWT_SECRET_KEY_PREVIOUS=...  # opcional durante rotação/migração de segredo
ADMIN_EMAIL=...
FLASK_ENV=production
RAILWAY_ENVIRONMENT=production
```

Para recursos do painel que disparam GitHub Actions, configure um destes tokens:

```env
GITHUB_ACTIONS_TOKEN=...
# ou
GITHUB_TOKEN=...
# ou
GITHUB_PAT=...
GITHUB_REPO=mateuspserra/frontend
```

## 📈 Métricas

- Cobertura de testes: ~30%
- Uptime: 99.9% (com ping automático)
- Response time: <200ms (média)

## 🤝 Contribuindo

1. Fork o projeto
2. Crie uma branch (`git checkout -b feature/nova-feature`)
3. Commit suas mudanças (`git commit -m 'Add nova feature'`)
4. Push para a branch (`git push origin feature/nova-feature`)
5. Abra um Pull Request

## Modo econômico (apenas `web`)

Se o plano do Railway não permitir criar `worker` e `beat`, o backend pode operar
com apenas o serviço `web` usando estas variáveis:

```env
INLINE_BACKGROUND_JOBS=true
INLINE_EXPIRY_SWEEP=true
EXPIRY_SWEEP_INTERVAL_SECONDS=3600
```

Nesse modo:
- emails são enviados de forma síncrona pelo processo web
- a expiração de assinaturas roda no próprio `/health`, no máximo uma vez por hora
- `Redis` continua recomendado para rate limiting, mas a API sobe mesmo se ele falhar

## Admin do painel

Para manter um login fixo do painel admin em ambiente novo, configure:

```env
ADMIN_PANEL_LOGIN=mateus@painel.com
ADMIN_PANEL_PASSWORD=Mateus2110@
ADMIN_PANEL_NAME=Painel Admin
```

Se configurado, o backend cria/sincroniza esse usuário admin automaticamente no startup.

## 📝 Licença

Este projeto está sob a licença MIT.

## 📞 Suporte

- Email: suporte@mototracker.com
- Issues: https://github.com/seu-usuario/mototracker-backend/issues
