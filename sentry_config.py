"""
Configuração do Sentry para monitoramento de erros
"""
import os
import sentry_sdk
from sentry_sdk.integrations.flask import FlaskIntegration
from sentry_sdk.integrations.celery import CeleryIntegration
from sentry_sdk.integrations.redis import RedisIntegration
from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration


def init_sentry(app):
    """
    Inicializa o Sentry para monitoramento de erros em produção.
    
    Para configurar:
    1. Crie uma conta em https://sentry.io
    2. Crie um novo projeto Python/Flask
    3. Copie o DSN e adicione como variável de ambiente SENTRY_DSN
    """
    sentry_dsn = os.environ.get('SENTRY_DSN', '').strip()
    
    if not sentry_dsn:
        app.logger.info('[SENTRY] SENTRY_DSN não configurado. Monitoramento desabilitado.')
        return
    
    environment = 'production' if (
        os.environ.get('RAILWAY_ENVIRONMENT')
        or os.environ.get('FLASK_ENV') == 'production'
    ) else 'development'
    
    sentry_sdk.init(
        dsn=sentry_dsn,
        integrations=[
            FlaskIntegration(),
            CeleryIntegration(),
            RedisIntegration(),
            SqlalchemyIntegration(),
        ],
        # Taxa de amostragem de performance (0.0 a 1.0)
        traces_sample_rate=0.1,
        
        # Taxa de amostragem de erros (1.0 = 100%)
        sample_rate=1.0,
        
        # Ambiente (production, staging, development)
        environment=environment,
        
        # Release (versão do app)
        release=(
            os.environ.get('RAILWAY_GIT_COMMIT_SHA')
            or os.environ.get('RAILWAY_GIT_COMMIT_HASH')
            or os.environ.get('GIT_COMMIT')
            or 'unknown'
        ),
        
        # Enviar PII (Personally Identifiable Information)
        send_default_pii=False,
        
        # Antes de enviar evento, podemos filtrar dados sensíveis
        before_send=before_send_filter,
    )
    
    app.logger.info(f'[SENTRY] Monitoramento ativado (env={environment})')


def before_send_filter(event, hint):
    """
    Filtro executado antes de enviar evento ao Sentry.
    Remove dados sensíveis como tokens, senhas, etc.
    """
    # Remove headers sensíveis
    if 'request' in event and 'headers' in event['request']:
        headers = event['request']['headers']
        sensitive_headers = ['Authorization', 'Cookie', 'X-Api-Key']
        for header in sensitive_headers:
            if header in headers:
                headers[header] = '[FILTERED]'
    
    # Remove dados sensíveis do body
    if 'request' in event and 'data' in event['request']:
        data = event['request']['data']
        if isinstance(data, dict):
            sensitive_fields = ['password', 'token', 'secret', 'api_key']
            for field in sensitive_fields:
                if field in data:
                    data[field] = '[FILTERED]'
    
    return event
