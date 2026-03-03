"""
routes/subscription.py — Gateway Mercado Pago com dois fluxos:

CARTAO  → Preapproval recorrente com free_trial de trial_days() dias
          Cobra automaticamente todo mes apos o trial.

PIX     → Pagamento unico via /v1/payments com metodo pix
          Gera QR Code + copia-e-cola na propria tela.
          Ativa Pro por plan_days() dias apos confirmacao do webhook.

Webhook aceita:
  - IPN legado:         GET/POST ?topic=...&id=...
  - Notifications v2:   POST JSON {"type":"...","data":{"id":"..."}}
"""

import os
import hmac
import hashlib
import requests
from datetime import date, timedelta, datetime, timezone
from flask import Blueprint, jsonify, request, current_app, g
from models import db, User, Subscription

subscription_bp = Blueprint('subscription', __name__)

MP_API = 'https://api.mercadopago.com'

# Leitura dinamica a cada request — garante que mudancas no Railway sao
# refletidas sem precisar reiniciar o servidor manualmente.
def cfg(key, default=''):
    return os.environ.get(key, default)

def mp_access_token():  return cfg('MP_ACCESS_TOKEN')
def mp_webhook_secret():return cfg('MP_WEBHOOK_SECRET')
def plan_price():       return float(cfg('PLAN_PRICE', '12.90'))
def plan_days():        return int(cfg('PLAN_DAYS', '30'))
def trial_days():       return int(cfg('TRIAL_DAYS', '7'))
def app_url():          return cfg('APP_URL', 'http://localhost:5000').rstrip('/')
def is_sandbox():       return cfg('MP_SANDBOX', 'false').lower() == 'true'

def mp_headers():
    token = mp_access_token()
    return {
        'Authorization':     f'Bearer {token}',
        'Content-Type':      'application/json',
        'X-Idempotency-Key': os.urandom(16).hex(),
    }


def get_or_create_subscription(user):
    sub = user.subscription
    if not sub:
        sub = Subscription(user_id=user.id, plan='free', status='free')
        db.session.add(sub)
        db.session.commit()
    return sub



# ── API: Cartao — cria Preapproval recorrente ──────────────────────────────────

@subscription_bp.route('/api/subscription/create', methods=['POST'])
def create_card_subscription():
    """
    Cria Preapproval com free_trial de trial_days() dias.
    Retorna init_point para redirecionar ao checkout do MP.
    """
    jwt_required = current_app.jwt_required
    # inline JWT check
    auth = request.headers.get('Authorization', '')
    if not auth.startswith('Bearer '):
        return jsonify({'error': 'Nao autenticado'}), 401
    import jwt as pyjwt
    try:
        secret = os.environ.get('JWT_SECRET_KEY', 'jwt-troque-em-producao')
        payload = pyjwt.decode(auth.split(' ', 1)[1], secret, algorithms=['HS256'])
        uid = payload['user_id']
    except Exception:
        return jsonify({'error': 'Token invalido'}), 401

    user = User.query.get(uid)
    if not user:
        return jsonify({'error': 'Usuario nao encontrado'}), 404

    if not mp_access_token():
        return jsonify({'error': 'Pagamentos nao configurados. Contate o suporte.'}), 500

    sub = get_or_create_subscription(user)

    payload = {
        'reason': 'Moto Tracker Pro — {} dias gratis, depois R$ {:.2f}/mes'.format(
            trial_days(), plan_price()),
        'external_reference': str(user.id),
        'payer_email': user.email,
        'auto_recurring': {
            'frequency':          1,
            'frequency_type':     'months',
            'transaction_amount': plan_price(),
            'currency_id':        'BRL',
            'free_trial': {
                'frequency':      trial_days(),
                'frequency_type': 'days',
            },
        },
        'back_url':         '{}/assinar/sucesso'.format(app_url()),
        'notification_url': '{}/api/subscription/webhook'.format(app_url()),
        'status':           'pending',
    }

    try:
        r = requests.post(
            '{}/preapproval'.format(MP_API),
            json=payload,
            headers=mp_headers(),
            timeout=15,
        )
        r.raise_for_status()
        data = r.json()

        sub.mp_subscription_id = data.get('id')
        db.session.commit()

        checkout_url = (
            data.get('sandbox_init_point') if is_sandbox() else None
        ) or data.get('init_point')

        current_app.logger.info(
            'Preapproval criado: id={} user={} sandbox={}'.format(
                data.get('id'), user.id, is_sandbox())
        )
        return jsonify({'init_point': checkout_url, 'preapproval_id': data.get('id')})

    except requests.HTTPError as e:
        status_code = e.response.status_code if e.response else 0
        body = e.response.text if e.response else ''
        current_app.logger.error('MP Preapproval HTTP {}: {}'.format(status_code, body[:500]))
        if status_code == 401:
            return jsonify({'error': 'Token do Mercado Pago invalido. Verifique MP_ACCESS_TOKEN.', 'detalhe': body[:200]}), 500
        if status_code == 400:
            import json as _json
            try:
                err = _json.loads(body)
                msg = err.get('message') or err.get('error') or body[:200]
            except Exception:
                msg = body[:200]
            return jsonify({'error': 'Erro MP: ' + msg}), 500
        return jsonify({'error': 'Erro ao criar assinatura (HTTP {}). Tente novamente.'.format(status_code)}), 500
    except requests.Timeout:
        return jsonify({'error': 'Timeout ao conectar com Mercado Pago.'}), 500
    except requests.exceptions.ConnectionError as e:
        current_app.logger.error('MP Preapproval ConnectionError: {}'.format(e))
        return jsonify({'error': 'Sem conexao com Mercado Pago. Verifique se o Railway permite saida de rede (egress). Detalhe: {}'.format(str(e)[:150])}), 500
    except requests.RequestException as e:
        current_app.logger.error('MP Preapproval RequestException: {}'.format(e))
        return jsonify({'error': 'Erro de conexao: {}'.format(str(e)[:150])}), 500


# ── API: Pix — cria pagamento unico ───────────────────────────────────────────

@subscription_bp.route('/api/subscription/pix', methods=['POST'])
def create_pix_payment():
    """
    Cria pagamento Pix de R$ plan_price() via /v1/payments.
    Retorna qr_code (base64 da imagem) e qr_code_base64 para exibir na tela.
    O usuario paga pelo app do banco e o webhook confirma automaticamente.
    """
    jwt_required = current_app.jwt_required
    # inline JWT check
    auth = request.headers.get('Authorization', '')
    if not auth.startswith('Bearer '):
        return jsonify({'error': 'Nao autenticado'}), 401
    import jwt as pyjwt
    try:
        secret = os.environ.get('JWT_SECRET_KEY', 'jwt-troque-em-producao')
        payload = pyjwt.decode(auth.split(' ', 1)[1], secret, algorithms=['HS256'])
        uid = payload['user_id']
    except Exception:
        return jsonify({'error': 'Token invalido'}), 401

    user = User.query.get(uid)
    if not user:
        return jsonify({'error': 'Usuario nao encontrado'}), 404

    if not mp_access_token():
        return jsonify({'error': 'Pagamentos nao configurados. Contate o suporte.'}), 500

    payload = {
        'transaction_amount': plan_price(),
        'description':        'Moto Tracker Pro — 1 mes',
        'payment_method_id':  'pix',
        'external_reference': str(user.id),
        'notification_url':   '{}/api/subscription/webhook'.format(app_url()),
        'payer': {
            'email': user.email,
            # CPF nao e obrigatorio para Pix no MP, mas melhora aprovacao
            # 'identification': {'type': 'CPF', 'number': '...'},
        },
        'metadata': {
            'plan_days': plan_days(),
        },
    }

    try:
        r = requests.post(
            '{}/v1/payments'.format(MP_API),
            json=payload,
            headers=mp_headers(),
            timeout=15,
        )
        r.raise_for_status()
        data = r.json()

        payment_id  = data.get('id')
        pix_data    = data.get('point_of_interaction', {}).get('transaction_data', {})
        qr_code     = pix_data.get('qr_code', '')           # string copia-e-cola
        qr_base64   = pix_data.get('qr_code_base64', '')    # imagem PNG em base64
        expiration  = data.get('date_of_expiration', '')

        # Salva o payment_id para rastrear via webhook
        sub = get_or_create_subscription(user)
        sub.mp_subscription_id = str(payment_id)
        db.session.commit()

        current_app.logger.info(
            'Pix criado: payment_id={} user={}'.format(payment_id, user.id)
        )
        return jsonify({
            'payment_id':   payment_id,
            'qr_code':      qr_code,
            'qr_base64':    qr_base64,
            'expiration':   expiration,
            'amount':       plan_price(),
        })

    except requests.HTTPError as e:
        status_code = e.response.status_code if e.response else 0
        body = e.response.text if e.response else ''
        current_app.logger.error('MP Pix HTTP {}: {}'.format(status_code, body[:500]))
        if status_code == 401:
            return jsonify({'error': 'Token do Mercado Pago invalido. Verifique MP_ACCESS_TOKEN.', 'detalhe': body[:200]}), 500
        if status_code == 400:
            import json as _json
            try:
                err = _json.loads(body)
                msg = err.get('message') or err.get('error') or body[:200]
            except Exception:
                msg = body[:200]
            return jsonify({'error': 'Erro MP: ' + msg}), 500
        return jsonify({'error': 'Erro ao gerar Pix (HTTP {}). Tente novamente.'.format(status_code)}), 500
    except requests.Timeout:
        return jsonify({'error': 'Timeout ao conectar com Mercado Pago.'}), 500
    except requests.exceptions.ConnectionError as e:
        current_app.logger.error('MP Pix ConnectionError: {}'.format(e))
        return jsonify({'error': 'Sem conexao com Mercado Pago. Verifique se o Railway permite saida de rede (egress). Detalhe: {}'.format(str(e)[:150])}), 500
    except requests.RequestException as e:
        current_app.logger.error('MP Pix RequestException: {}'.format(e))
        return jsonify({'error': 'Erro de conexao: {}'.format(str(e)[:150])}), 500


# ── API: Pix — polling de status ──────────────────────────────────────────────

@subscription_bp.route('/api/subscription/pix/status/<int:payment_id>')
def pix_payment_status(payment_id):
    """
    Consultado pelo frontend a cada 5s para detectar confirmacao do Pix.
    Retorna o status atual do pagamento no MP.
    """
    auth = request.headers.get('Authorization', '')
    if not auth.startswith('Bearer '):
        return jsonify({'error': 'Nao autenticado'}), 401
    import jwt as pyjwt
    try:
        secret = os.environ.get('JWT_SECRET_KEY', 'jwt-troque-em-producao')
        payload = pyjwt.decode(auth.split(' ', 1)[1], secret, algorithms=['HS256'])
        uid = payload['user_id']
    except Exception:
        return jsonify({'error': 'Token invalido'}), 401

    if not mp_access_token():
        return jsonify({'status': 'unknown'}), 200

    try:
        r = requests.get(
            '{}/v1/payments/{}'.format(MP_API, payment_id),
            headers=mp_headers(),
            timeout=8,
        )
        r.raise_for_status()
        data   = r.json()
        status = data.get('status', 'unknown')
        return jsonify({'status': status, 'status_detail': data.get('status_detail', '')})
    except Exception as e:
        current_app.logger.error('Erro ao consultar status Pix {}: {}'.format(payment_id, e))
        return jsonify({'status': 'unknown'}), 200


# ── Webhook ────────────────────────────────────────────────────────────────────

@subscription_bp.route('/api/subscription/webhook', methods=['GET', 'POST'])
def webhook():
    """
    Aceita IPN legado (query string) e Notifications v2 (JSON body).
    Responde sempre 200 para nao desativar notificacoes no painel MP.
    """
    # Validacao de assinatura HMAC (opcional)
    if mp_webhook_secret() and request.method == 'POST':
        sig_header = request.headers.get('x-signature', '')
        req_id     = request.headers.get('x-request-id', '')
        if sig_header:
            parts    = dict(p.split('=', 1) for p in sig_header.split(',') if '=' in p)
            ts       = parts.get('ts', '')
            v1       = parts.get('v1', '')
            data_id  = request.args.get('data.id', '')
            manifest = 'id:{};request-id:{};ts:{};'.format(data_id, req_id, ts)
            expected = hmac.new(
                mp_webhook_secret().encode(),
                manifest.encode(),
                hashlib.sha256
            ).hexdigest()
            if not hmac.compare_digest(expected, v1):
                current_app.logger.warning('Webhook MP: assinatura invalida')
                return jsonify({'ok': False}), 401

    # Detecta formato: IPN (query string) ou Notifications v2 (JSON)
    topic  = request.args.get('topic', '') or request.args.get('type', '')
    obj_id = request.args.get('id', '')

    body = request.get_json(silent=True) or {}
    if not topic and body:
        topic  = body.get('type', '')
        obj_id = str(body.get('data', {}).get('id', ''))

    current_app.logger.info('MP Webhook: topic={!r} id={!r}'.format(topic, obj_id))

    if topic in ('subscription_preapproval', 'preapproval'):
        _process_preapproval(obj_id)
    elif topic == 'payment':
        _process_payment(obj_id)
    # outros topics ignorados silenciosamente

    return jsonify({'ok': True}), 200


# ── Handlers internos ──────────────────────────────────────────────────────────

def _process_preapproval(preapproval_id):
    """Processa mudanca de status de assinatura por cartao."""
    if not preapproval_id:
        return
    try:
        r = requests.get(
            '{}/preapproval/{}'.format(MP_API, preapproval_id),
            headers=mp_headers(), timeout=10
        )
        r.raise_for_status()
        pa = r.json()
    except Exception as e:
        current_app.logger.error('Erro ao consultar preapproval {}: {}'.format(preapproval_id, e))
        return

    mp_status   = pa.get('status')
    user_id_str = pa.get('external_reference', '')
    payer_email = pa.get('payer_email', '')

    try:
        user_id = int(user_id_str)
    except (ValueError, TypeError):
        return

    user = User.query.get(user_id)
    if not user:
        return

    sub = get_or_create_subscription(user)
    sub.mp_subscription_id = preapproval_id
    sub.mp_payer_email     = payer_email
    today = date.today()

    if mp_status == 'authorized':
        sub.plan        = 'pro'
        sub.status      = 'trial'
        sub.expiry_date = today + timedelta(days=trial_days())
        current_app.logger.info(
            'Trial (cartao) ativado: user={} ate {}'.format(user_id, sub.expiry_date)
        )
    elif mp_status == 'paused':
        sub.status = 'paused'
    elif mp_status == 'cancelled':
        sub.status = 'cancelled'

    db.session.commit()


def _process_payment(payment_id):
    """
    Processa pagamento — tanto cobrancas mensais do cartao quanto Pix unico.
    approved  → ativa/estende Pro por plan_days() dias
    rejected/cancelled/refunded → marca como expirado
    """
    if not payment_id:
        return
    try:
        r = requests.get(
            '{}/v1/payments/{}'.format(MP_API, payment_id),
            headers=mp_headers(), timeout=10
        )
        r.raise_for_status()
        payment = r.json()
    except Exception as e:
        current_app.logger.error('Erro ao consultar pagamento {}: {}'.format(payment_id, e))
        return

    mp_status        = payment.get('status')
    mp_method        = payment.get('payment_method_id', '')
    user_id_str      = payment.get('external_reference', '')
    payer_email      = payment.get('payer', {}).get('email', '')
    amount           = payment.get('transaction_amount', 0)

    try:
        user_id = int(user_id_str)
    except (ValueError, TypeError):
        return

    user = User.query.get(user_id)
    if not user:
        return

    sub   = get_or_create_subscription(user)
    today = date.today()

    if mp_status == 'approved':
        base = sub.expiry_date if (sub.expiry_date and sub.expiry_date > today) else today
        sub.plan              = 'pro'
        sub.status            = 'active'
        sub.expiry_date       = base + timedelta(days=plan_days())
        sub.last_payment_date = today
        sub.mp_payer_email    = payer_email
        current_app.logger.info(
            'Pagamento aprovado ({}) user={} R${} ate {}'.format(
                mp_method, user_id, amount, sub.expiry_date)
        )
    elif mp_status in ('rejected', 'cancelled', 'refunded', 'charged_back'):
        # So marca como expirado se nao for pagamento Pix que o usuario nao concluiu
        if sub.status not in ('trial', 'active'):
            sub.status = 'expired'
        current_app.logger.info(
            'Pagamento falhou ({}) user={} status={} detalhe={}'.format(
                mp_method, user_id, mp_status, payment.get('status_detail', ''))
        )
    elif mp_status == 'pending':
        current_app.logger.info(
            'Pagamento pendente ({}) user={} id={}'.format(mp_method, user_id, payment_id)
        )

    db.session.commit()


# ── API: status da assinatura ──────────────────────────────────────────────────

@subscription_bp.route("/api/subscription/status")
def subscription_status():
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        return jsonify({"error": "Nao autenticado"}), 401
    import jwt as pyjwt
    try:
        secret = os.environ.get("JWT_SECRET_KEY", "jwt-troque-em-producao")
        payload = pyjwt.decode(auth.split(" ", 1)[1], secret, algorithms=["HS256"])
        uid = payload["user_id"]
    except Exception:
        return jsonify({"error": "Token invalido"}), 401
    user = User.query.get(uid)
    if not user:
        return jsonify({"error": "Nao encontrado"}), 404
    sub = get_or_create_subscription(user)
    return jsonify(sub.to_dict())


# ── API: cancelar assinatura por cartao ───────────────────────────────────────

@subscription_bp.route('/api/subscription/cancel', methods=['POST'])
def cancel_subscription():
    """Cancela o Preapproval no MP. Acesso continua ate fim do periodo pago."""
    jwt_required = current_app.jwt_required
    # inline JWT check
    auth = request.headers.get('Authorization', '')
    if not auth.startswith('Bearer '):
        return jsonify({'error': 'Nao autenticado'}), 401
    import jwt as pyjwt
    try:
        secret = os.environ.get('JWT_SECRET_KEY', 'jwt-troque-em-producao')
        payload = pyjwt.decode(auth.split(' ', 1)[1], secret, algorithms=['HS256'])
        uid = payload['user_id']
    except Exception:
        return jsonify({'error': 'Token invalido'}), 401

    user = User.query.get(uid)
    if not user:
        return jsonify({'error': 'Usuario nao encontrado'}), 404

    sub = get_or_create_subscription(user)

    if not sub.mp_subscription_id:
        return jsonify({'error': 'Nenhuma assinatura ativa encontrada.'}), 400

    if not mp_access_token():
        return jsonify({'error': 'Pagamentos nao configurados.'}), 500

    try:
        r = requests.patch(
            '{}/preapproval/{}'.format(MP_API, sub.mp_subscription_id),
            json={'status': 'cancelled'},
            headers=mp_headers(),
            timeout=10,
        )
        r.raise_for_status()
        sub.status = 'cancelled'
        db.session.commit()
        current_app.logger.info('Cancelamento pelo usuario: user={}'.format(user.id))
        return jsonify({'ok': True})
    except requests.HTTPError as e:
        body = e.response.text if e.response else ''
        current_app.logger.error('Erro ao cancelar no MP: {} - {}'.format(e, body))
        return jsonify({'error': 'Erro ao cancelar. Tente novamente.'}), 500
    except requests.RequestException as e:
        current_app.logger.error('Erro de conexao ao cancelar: {}'.format(e))
        return jsonify({'error': 'Erro de conexao. Tente novamente.'}), 500



# ── Debug: diagnostico de configuracao (somente admin) ───────────────────────

@subscription_bp.route('/api/subscription/debug')
def debug_config():
    auth  = request.headers.get('Authorization', '')
    uid   = None
    if auth.startswith('Bearer '):
        import jwt as pyjwt
        try:
            secret = os.environ.get('JWT_SECRET_KEY', 'jwt-troque-em-producao')
            payload = pyjwt.decode(auth.split(' ', 1)[1], secret, algorithms=['HS256'])
            uid = payload['user_id']
        except Exception:
            pass
    admin = User.query.get(uid) if uid else None
    if not admin or not admin.is_admin:
        return jsonify({'error': 'Acesso negado'}), 403

    token = mp_access_token()
    masked = (token[:10] + '...' + token[-4:]) if len(token) > 14 else ('VAZIO' if not token else '***')

    result = {
        'MP_ACCESS_TOKEN':   masked,
        'token_presente':    bool(token),
        'token_prefixo':     token[:8] if token else 'N/A',
        'MP_SANDBOX':        is_sandbox(),
        'APP_URL':           app_url(),
        'PLAN_PRICE':        plan_price(),
        'TRIAL_DAYS':        trial_days(),
        'PLAN_DAYS':         plan_days(),
    }

    # Testa rede geral primeiro (httpbin nao requer auth)
    try:
        r0 = requests.get('https://httpbin.org/get', timeout=5)
        result['rede_externa'] = 'OK (HTTP {})'.format(r0.status_code)
    except requests.exceptions.ConnectionError as e:
        result['rede_externa'] = 'BLOQUEADA — Railway egress desativado? Detalhe: {}'.format(str(e)[:150])
    except Exception as e:
        result['rede_externa'] = 'FALHOU: {}'.format(str(e)[:100])

    # Testa conexao com o MP
    if token:
        try:
            r = requests.get(
                'https://api.mercadopago.com/users/me',
                headers=mp_headers(),
                timeout=5
            )
            result['mp_conexao'] = 'OK (HTTP {})'.format(r.status_code)
            if r.status_code == 200:
                me = r.json()
                result['mp_user_id']   = me.get('id')
                result['mp_user_site'] = me.get('site_id')
                result['mp_user_email']= me.get('email')
            else:
                result['mp_conexao_erro'] = r.text[:200]
        except requests.exceptions.ConnectionError as e:
            result['mp_conexao'] = 'BLOQUEADA: {}'.format(str(e)[:150])
        except Exception as e:
            result['mp_conexao'] = 'FALHOU: {}'.format(str(e)[:100])
    else:
        result['mp_conexao'] = 'Token ausente — nao testado'

    return jsonify(result)

# ── Admin: ativar Pro manualmente ─────────────────────────────────────────────

@subscription_bp.route('/api/admin/subscription/activate', methods=['POST'])
def admin_activate():
    auth  = request.headers.get('Authorization', '')
    uid   = None
    if auth.startswith('Bearer '):
        import jwt as pyjwt
        try:
            secret = os.environ.get('JWT_SECRET_KEY', 'jwt-troque-em-producao')
            payload = pyjwt.decode(auth.split(' ', 1)[1], secret, algorithms=['HS256'])
            uid = payload['user_id']
        except Exception:
            pass
    admin = User.query.get(uid) if uid else None
    if not admin or not admin.is_admin:
        return jsonify({'error': 'Acesso negado'}), 403

    data      = request.get_json() or {}
    target_id = data.get('user_id')
    days      = int(data.get('days', plan_days()))

    target = User.query.get(target_id)
    if not target:
        return jsonify({'error': 'Usuario nao encontrado'}), 404

    sub   = get_or_create_subscription(target)
    today = date.today()
    base  = sub.expiry_date if (sub.expiry_date and sub.expiry_date > today) else today
    sub.plan        = 'pro'
    sub.status      = 'active'
    sub.expiry_date = base + timedelta(days=days)
    db.session.commit()

    current_app.logger.info(
        'Admin {} ativou Pro para {} por {} dias'.format(admin.email, target.email, days)
    )
    return jsonify({'ok': True, 'expiry_date': sub.expiry_date.isoformat()})


@subscription_bp.route('/api/admin/subscription/revoke', methods=['POST'])
def admin_revoke():
    auth  = request.headers.get('Authorization', '')
    uid   = None
    if auth.startswith('Bearer '):
        import jwt as pyjwt
        try:
            secret = os.environ.get('JWT_SECRET_KEY', 'jwt-troque-em-producao')
            payload = pyjwt.decode(auth.split(' ', 1)[1], secret, algorithms=['HS256'])
            uid = payload['user_id']
        except Exception:
            pass
    admin = User.query.get(uid) if uid else None
    if not admin or not admin.is_admin:
        return jsonify({'error': 'Acesso negado'}), 403

    data      = request.get_json() or {}
    target_id = data.get('user_id')

    target = User.query.get(target_id)
    if not target:
        return jsonify({'error': 'Usuario nao encontrado'}), 404

    sub = get_or_create_subscription(target)
    sub.plan        = 'free'
    sub.status      = 'free'
    sub.expiry_date = None
    db.session.commit()

    current_app.logger.info(
        'Admin {} revogou Pro de {}'.format(admin.email, target.email)
    )
    return jsonify({'ok': True})
