# MotoTracker Backend API

API REST para o aplicativo MotoTracker - controle de corridas e manutenções para motoboys.

## 🚀 Stack

- **Framework:** Flask 3.1
- **Database:** PostgreSQL (via SQLAlchemy)
- **Cache/Queue:** Redis + Celery
- **Auth:** JWT
- **Deploy:** Render.com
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
| Staging | `develop` | `https://mototracker-api-staging.onrender.com` |
| Production | `main` | `https://mototracker-api.onrender.com` |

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

### Render.com

1. Conectar repositório no Render
2. Criar Web Service
3. Configurar variáveis de ambiente
4. Deploy automático no push para `main`

### Variáveis de Ambiente Obrigatórias

```
DATABASE_URL=postgresql://...
REDIS_URL=redis://...
SECRET_KEY=...
JWT_SECRET_KEY=...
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

## 📝 Licença

Este projeto está sob a licença MIT.

## 📞 Suporte

- Email: suporte@mototracker.com
- Issues: https://github.com/seu-usuario/mototracker-backend/issues
