# MotoTracker Backend API

API REST para o aplicativo MotoTracker - controle de corridas e manutenções para motoboys.

## 🚀 Stack

- **Framework:** Flask 3.1
- **Database:** PostgreSQL (via SQLAlchemy)
- **Cache/Queue:** Redis + Celery
- **Auth:** JWT
- **Deploy:** VM Vultr com Docker Compose + Nginx
- **Monitoring:** logs da aplicacao; a integracao com Sentry existe no repositorio, mas o backend esta com ela desativada no estado atual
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

## Operacao da VM

Runbooks atuais da stack:

- [Stack atual](docs/operations/STACK_ATUAL.md)
- [Redeploy mensal para nova VM](docs/operations/REDEPLOY_NOVA_VM.md)
- [Backup e recuperacao do banco](docs/operations/BACKUP_E_RECUPERACAO.md)

## 📊 Monitoramento

### Sentry
- O backend inicializa o Sentry de forma fail-safe quando `SENTRY_DSN` estiver configurado.
- Sem `SENTRY_DSN`, o monitoramento permanece desabilitado por configuracao.

### Uptime Monitor
- GitHub Actions ping automatico a cada 10 minutos em `health`, `readiness` e sweep operacional dedicado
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
| Preview / Staging | `develop` | historico/desativado |
| Production | `main` | `https://mateusserradev.ddns.net` |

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
- Senhas hasheadas via `werkzeug.security.generate_password_hash`
- Revogacao server-side por usuario com rotacao de token em logout e troca de senha

## 🚀 Deploy

### VM Vultr

1. Configurar a VM com Docker, Docker Compose e Nginx.
2. Criar o arquivo `.env.vultr` a partir de `.env.vultr.example`.
3. Subir `db`, `redis`, `web`, `worker` e `beat` com `docker compose -f docker-compose.vultr.yml up -d --build`.
4. Publicar a API via Nginx/HTTPS em `https://mateusserradev.ddns.net`.
5. Validar `/health`, `/api/readiness` e os fluxos do app/painel.

### Variáveis de Ambiente Obrigatórias

```
DATABASE_URL=postgresql://...
REDIS_URL=redis://...
SECRET_KEY=...
JWT_SECRET_KEY=...
JWT_SECRET_KEY_PREVIOUS=...  # opcional durante rotação/migração de segredo
ADMIN_EMAIL=...
FLASK_ENV=production
APP_ENV=production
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

- Cobertura de testes automatizados: varia por modulo; valide com `pytest --cov` antes de usar qualquer numero como referencia
- Nao ha SLO/SLA formalizado nem medicao versionada de uptime ou latencia neste repositorio

## 🤝 Contribuindo

1. Fork o projeto
2. Crie uma branch (`git checkout -b feature/nova-feature`)
3. Commit suas mudanças (`git commit -m 'Add nova feature'`)
4. Push para a branch (`git push origin feature/nova-feature`)
5. Abra um Pull Request

## Modo econômico (apenas `web`)

Se a VM for operada com menos recursos, o backend pode funcionar temporariamente
com apenas o serviço `web` usando estas variáveis:

```env
INLINE_BACKGROUND_JOBS=true
INLINE_EXPIRY_SWEEP=true
EXPIRY_SWEEP_INTERVAL_SECONDS=3600
```

Nesse modo:
- emails são enviados de forma síncrona pelo processo web
- a expiração de assinaturas roda via `/api/ops/inline-expiry-sweep`, no máximo uma vez por hora
- `Redis` continua recomendado para rate limiting, mas a API sobe mesmo se ele falhar

## Admin do painel

Para manter acesso fixo ao painel admin em ambiente novo, configure uma chave unica. O operador nao digita email no painel; `ADMIN_PANEL_LOGIN` e apenas o identificador interno opcional do usuario admin no banco. Se omitido, o backend usa um identificador interno padrao.

```env
ADMIN_PANEL_LOGIN=admin@example.com
ADMIN_PANEL_ACCESS_KEY=troque-esta-chave-em-producao
ADMIN_PANEL_NAME=Painel Admin
# ADMIN_PANEL_PASSWORD=troque-esta-chave-em-producao
```

Se configurado, o backend cria/sincroniza esse usuário admin automaticamente no startup.

## 📝 Licença

Este projeto está sob a licença MIT.

## 📞 Suporte

- Email: suporte@mototracker.com
- Issues: https://github.com/seu-usuario/mototracker-backend/issues
