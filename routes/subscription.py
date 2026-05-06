"""
routes/subscription.py — Gateway Mercado Pago com dois fluxos:

CARTAO  → Preapproval recorrente mensal.
          Trial já foi concedido no cadastro (DeviceTrial). Ao autorizar o
          cartão, ativa diretamente como 'active' pelo plan_days() restantes,
          sem sobrescrever trial existente.

PIX     → Pagamento único via /v1/payments com método pix.
          Gera QR Code + copia-e-cola na própria tela.
          Ativa Pro por plan_days() dias após confirmação do webhook.

Webhook aceita:
  - IPN legado:         GET/POST ?topic=...&id=...
  - Notifications v2:   POST JSON {"type":"...","data":{"id":"..."}}
"""

import os
import json
import hmac
import hashlib
import requests
from datetime import date, timedelta, datetime, timezone
from flask import Blueprint, jsonify, request, current_app
from models import db, User, Subscription, Coupon, AppConfig
from auth import jwt_required, current_user
from google_play_billing import (
    GooglePlayBillingError,
    acknowledge_subscription as acknowledge_google_play_subscription,
    fetch_subscription_purchase,
    google_play_package_name,
    parse_google_play_subscription,
)

subscription_bp = Blueprint('subscription', __name__)

MP_API = 'https://api.mercadopago.com'


# ── Helpers de configuração ────────────────────────────────────────────────────

def cfg(key, default=''):
    return os.environ.get(key, default)

def mp_access_token():   return cfg('MP_ACCESS_TOKEN')
def mp_webhook_secret(): return cfg('MP_WEBHOOK_SECRET')
def plan_price():        return float(cfg('PLAN_PRICE', '12.90'))
def plan_days():         return int(cfg('PLAN_DAYS', '30'))
def app_url():           return cfg('APP_URL', 'http://localhost:5000').rstrip('/')
def is_sandbox():        return cfg('MP_SANDBOX', 'false').lower() == 'true'
def is_production():     return bool(cfg('APP_ENV') == 'production' or cfg('FLASK_ENV') == 'production')

def mp_headers():
    return {
        'Authorization':     f'Bearer {mp_access_token()}',
        'Content-Type':      'application/json',
        'X-Idempotency-Key': os.urandom(16).hex(),
    }


def _require_user():
    user = current_user()
    if not user:
        return None, (jsonify({'error': 'Usuário não encontrado'}), 404)
    return user, None


def get_or_create_subscription(user):
    sub = user.subscription
    if not sub:
        sub = Subscription(user_id=user.id, plan='free', status='free')
        db.session.add(sub)
        db.session.commit()
    return sub


def _coupon_is_expired(coupon: Coupon) -> bool:
    if not coupon.expires_at:
        return False
    expires_at = coupon.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return expires_at <= datetime.now(timezone.utc)


def _assigned_coupon_key(user_id: int) -> str:
    return f'assigned_coupon_user_{user_id}'


def _clear_assigned_coupon(user_id: int):
    row = db.session.get(AppConfig, _assigned_coupon_key(user_id))
    if row:
        db.session.delete(row)
        db.session.commit()


def _get_user_assigned_coupon(user) -> Coupon | None:
    row = db.session.get(AppConfig, _assigned_coupon_key(user.id))
    if not row or not row.value:
        return None
    try:
        payload = row.value
        if isinstance(payload, str):
            payload = payload.strip()
            data = {} if not payload else json.loads(payload)
        else:
            data = {}
        code = str(data.get('code', '')).strip().upper()
    except Exception:
        _clear_assigned_coupon(user.id)
        return None
    if not code:
        _clear_assigned_coupon(user.id)
        return None
    coupon = Coupon.query.filter_by(code=code, active=True).first()
    if not coupon:
        _clear_assigned_coupon(user.id)
        return None
    if _coupon_is_expired(coupon):
        _clear_assigned_coupon(user.id)
        return None
    if coupon.max_uses > 0 and coupon.used_count >= coupon.max_uses:
        _clear_assigned_coupon(user.id)
        return None
    return coupon


def _resolve_coupon_price(coupon_code: str, base_price: float):
    code = (coupon_code or '').strip().upper()
    if not code:
        return None, round(base_price, 2), None

    coupon = Coupon.query.filter_by(code=code, active=True).first()
    if not coupon:
        return None, None, (jsonify({'error': 'Cupom inválido ou inativo'}), 400)

    if _coupon_is_expired(coupon):
        return None, None, (jsonify({'error': 'Cupom expirado'}), 400)

    if coupon.max_uses > 0 and coupon.used_count >= coupon.max_uses:
        return None, None, (jsonify({'error': 'Limite de usos deste cupom esgotado'}), 400)

    discount_amount = (base_price * coupon.discount_pct) / 100
    final_price = max(1.0, base_price - discount_amount)
    return coupon, round(final_price, 2), None


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _to_utc_datetime(value):
    if not value:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    return None


def _get_subscription_base_datetime(expiry_date):
    now = _utc_now()
    expiry_dt = _to_utc_datetime(expiry_date)
    if expiry_dt and expiry_dt > now:
        return expiry_dt
    return now


def _is_recurring_subscription_id(value) -> bool:
    raw = str(value or '').strip()
    return bool(raw) and not raw.isdigit()


def _apply_google_play_subscription_state(sub, parsed):
    expiry_time = parsed.get('expiry_time')
    internal_status = parsed.get('internal_status') or 'free'

    sub.billing_provider = 'google_play'
    sub.billing_product_id = parsed.get('product_id') or sub.billing_product_id
    sub.billing_purchase_token = (
        parsed.get('purchase_token') or sub.billing_purchase_token
    )
    sub.billing_order_id = parsed.get('order_id') or sub.billing_order_id
    sub.billing_auto_renewing = bool(parsed.get('auto_renewing'))
    sub.expiry_date = expiry_time

    if internal_status in ('active', 'cancelled', 'paused', 'expired'):
        sub.plan = 'pro'
        sub.status = internal_status
        if internal_status == 'active':
            sub.last_payment_date = _utc_now().date()
    else:
        sub.plan = 'free'
        sub.status = 'free'
        sub.last_payment_date = None


def _sync_google_play_subscription(sub, package_name=''):
    if sub.billing_provider != 'google_play' or not sub.billing_purchase_token:
        return sub

    payload = fetch_subscription_purchase(
        sub.billing_purchase_token,
        package_name=package_name or google_play_package_name(),
    )
    parsed = parse_google_play_subscription(
        payload,
        fallback_product_id=sub.billing_product_id or '',
    )
    parsed['purchase_token'] = sub.billing_purchase_token
    _apply_google_play_subscription_state(sub, parsed)
    return sub


# ── API: Cartão — cria Preapproval recorrente ─────────────────────────────────

@subscription_bp.route('/api/subscription/create', methods=['POST'])
@jwt_required
def create_card_subscription():
    """
    Cria Preapproval recorrente mensal.
    O trial já foi concedido no cadastro — não duplica aqui.
    Retorna init_point para redirecionar ao checkout do MP.
    """
    user, err = _require_user()
    if err:
        return err

    data = request.get_json(silent=True) or {}
    coupon_code = (data.get('coupon') or '').strip()
    base_price = plan_price()
    used_coupon = None
    final_price = round(base_price, 2)
    if coupon_code:
        used_coupon, final_price, coupon_err = _resolve_coupon_price(coupon_code, base_price)
        if coupon_err:
            return coupon_err
    else:
        assigned_coupon = _get_user_assigned_coupon(user)
        if assigned_coupon:
            discount_amount = (base_price * assigned_coupon.discount_pct) / 100
            final_price = max(1.0, base_price - discount_amount)
            final_price = round(final_price, 2)
            used_coupon = assigned_coupon

    if not mp_access_token():
        return jsonify({'error': 'Pagamentos nao configurados. Contate o suporte.'}), 500

    sub = get_or_create_subscription(user)

    payload = {
        'reason':             'Moto Tracker Pro — R$ {:.2f}/mes'.format(final_price),
        'external_reference': str(user.id),
        'payer_email':        user.email,
        'auto_recurring': {
            'frequency':          1,
            'frequency_type':     'months',
            'transaction_amount': final_price,
            'currency_id':        'BRL',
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
        
        if used_coupon:
            used_coupon.used_count += 1
            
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
        body        = e.response.text if e.response else ''
        current_app.logger.error('MP Preapproval HTTP {}: {}'.format(status_code, body[:500]))
        if status_code == 401:
            return jsonify({'error': 'Token do Mercado Pago invalido. Verifique MP_ACCESS_TOKEN.', 'detalhe': body[:200]}), 500
        if status_code == 400:
            import json as _json
            try:
                err_body = _json.loads(body)
                msg = err_body.get('message') or err_body.get('error') or body[:200]
            except Exception:
                msg = body[:200]
            return jsonify({'error': 'Erro MP: ' + msg}), 500
        return jsonify({'error': 'Erro ao criar assinatura (HTTP {}). Tente novamente.'.format(status_code)}), 500
    except requests.Timeout:
        return jsonify({'error': 'Timeout ao conectar com Mercado Pago.'}), 500
    except requests.exceptions.ConnectionError as e:
        current_app.logger.error('MP Preapproval ConnectionError: {}'.format(e))
        return jsonify({'error': 'Sem conexao com Mercado Pago. Verifique a saida de rede do servidor. Detalhe: {}'.format(str(e)[:150])}), 500
    except requests.RequestException as e:
        current_app.logger.error('MP Preapproval RequestException: {}'.format(e))
        return jsonify({'error': 'Erro de conexao: {}'.format(str(e)[:150])}), 500


# ── API: Pix — cria pagamento único ───────────────────────────────────────────

@subscription_bp.route('/api/subscription/pix', methods=['POST'])
@jwt_required
def create_pix_payment():
    """
    Cria pagamento Pix via /v1/payments.
    Retorna qr_code e qr_base64.
    """
    user, err = _require_user()
    if err:
        return err
        
    data = request.get_json(silent=True) or {}
    coupon_code = (data.get('coupon') or '').strip()
    base_price = plan_price()
    used_coupon = None
    final_price = round(base_price, 2)
    if coupon_code:
        used_coupon, final_price, coupon_err = _resolve_coupon_price(coupon_code, base_price)
        if coupon_err:
            return coupon_err
    else:
        assigned_coupon = _get_user_assigned_coupon(user)
        if assigned_coupon:
            discount_amount = (base_price * assigned_coupon.discount_pct) / 100
            final_price = max(1.0, base_price - discount_amount)
            final_price = round(final_price, 2)
            used_coupon = assigned_coupon

    if not mp_access_token():
        return jsonify({'error': 'Pagamentos nao configurados. Contate o suporte.'}), 500

    payload = {
        'transaction_amount': final_price,
        'description':        'Moto Tracker Pro — 1 mes',
        'payment_method_id':  'pix',
        'external_reference': str(user.id),
        'notification_url':   '{}/api/subscription/webhook'.format(app_url()),
        'payer': {
            'email': user.email,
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

        payment_id = data.get('id')
        pix_data   = data.get('point_of_interaction', {}).get('transaction_data', {})
        qr_code    = pix_data.get('qr_code', '')
        qr_base64  = pix_data.get('qr_code_base64', '')
        expiration = data.get('date_of_expiration', '')

        get_or_create_subscription(user)
        
        if used_coupon:
            used_coupon.used_count += 1
            
        db.session.commit()

        current_app.logger.info('Pix criado: payment_id={} user={}'.format(payment_id, user.id))
        return jsonify({
            'payment_id': payment_id,
            'qr_code':    qr_code,
            'qr_base64':  qr_base64,
            'expiration': expiration,
            'amount':     final_price,
        })

    except requests.HTTPError as e:
        status_code = e.response.status_code if e.response else 0
        body        = e.response.text if e.response else ''
        current_app.logger.error('MP Pix HTTP {}: {}'.format(status_code, body[:500]))
        if status_code == 401:
            return jsonify({'error': 'Token do Mercado Pago invalido. Verifique MP_ACCESS_TOKEN.', 'detalhe': body[:200]}), 500
        if status_code == 400:
            import json as _json
            try:
                err_body = _json.loads(body)
                msg = err_body.get('message') or err_body.get('error') or body[:200]
            except Exception:
                msg = body[:200]
            return jsonify({'error': 'Erro MP: ' + msg}), 500
        return jsonify({'error': 'Erro ao gerar Pix (HTTP {}). Tente novamente.'.format(status_code)}), 500
    except requests.Timeout:
        return jsonify({'error': 'Timeout ao conectar com Mercado Pago.'}), 500
    except requests.exceptions.ConnectionError as e:
        current_app.logger.error('MP Pix ConnectionError: {}'.format(e))
        return jsonify({'error': 'Sem conexao com Mercado Pago. Verifique a saida de rede do servidor. Detalhe: {}'.format(str(e)[:150])}), 500
    except requests.RequestException as e:
        current_app.logger.error('MP Pix RequestException: {}'.format(e))
        return jsonify({'error': 'Erro de conexao: {}'.format(str(e)[:150])}), 500


# ── API: Cupons — validação  ──────────────────────────────────────────────────

@subscription_bp.route('/api/subscription/validate-coupon', methods=['POST'])
@jwt_required
def validate_coupon():
    _, err = _require_user()
    if err:
        return err

    data = request.get_json(silent=True) or {}
    code = data.get('code', '').strip().upper()

    if not code:
        return jsonify({'error': 'Código do cupom não fornecido'}), 400

    coupon = Coupon.query.filter_by(code=code, active=True).first()
    if not coupon:
        return jsonify({'error': 'Cupom inválido ou inativo'}), 400

    if _coupon_is_expired(coupon):
        return jsonify({'error': 'Cupom expirado'}), 400

    if coupon.max_uses > 0 and coupon.used_count >= coupon.max_uses:
        return jsonify({'error': 'Limite de usos deste cupom esgotado'}), 400

    base_price = plan_price()
    discount_amount = (base_price * coupon.discount_pct) / 100
    final_price = max(1.0, base_price - discount_amount)

    return jsonify({
        'ok': True,
        'code': coupon.code,
        'discount_pct': coupon.discount_pct,
        'original_price': base_price,
        'final_price': final_price
    })

@subscription_bp.route('/api/subscription/pix/status/<int:payment_id>')
@jwt_required
def pix_payment_status(payment_id):
    """Consultado pelo frontend a cada 5s para detectar confirmação do Pix."""
    _, err = _require_user()
    if err:
        return err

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
    Responde sempre 200 para não desativar notificações no painel MP.
    """
    # Validação de assinatura HMAC — obrigatória em produção
    if request.method == 'POST':
        secret = mp_webhook_secret()
        if not secret:
            if is_production():
                current_app.logger.warning('Webhook MP rejeitado: MP_WEBHOOK_SECRET não configurado')
                return jsonify({'ok': False, 'error': 'Webhook secret não configurado'}), 403
        elif secret:
            sig_header = request.headers.get('x-signature', '')
            req_id     = request.headers.get('x-request-id', '')
            if sig_header:
                parts    = dict(p.split('=', 1) for p in sig_header.split(',') if '=' in p)
                ts       = parts.get('ts', '')
                v1       = parts.get('v1', '')
                data_id  = request.args.get('data.id', '')
                manifest = 'id:{};request-id:{};ts:{};'.format(data_id, req_id, ts)
                expected = hmac.new(
                    secret.encode(),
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

    return jsonify({'ok': True}), 200


# ── Handlers internos ──────────────────────────────────────────────────────────

def _process_preapproval(preapproval_id):
    """
    Processa mudança de status de assinatura por cartão.

    FIX: Ao receber 'authorized', NÃO sobrescreve um trial ativo nem cria
    um segundo trial. Apenas ativa 'active' por plan_days() dias a partir
    de hoje (ou estende a partir de expiry_date se já ativo).
    """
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

    user = db.session.get(User, user_id)
    if not user:
        return

    sub = get_or_create_subscription(user)
    sub.mp_subscription_id = preapproval_id
    sub.mp_payer_email     = payer_email
    now = _utc_now()

    if mp_status == 'authorized':
        # Nunca concede trial via webhook de cartão — trial já foi dado no cadastro.
        # Se o usuário ainda está em trial ativo, preserva a data atual.
        # Caso contrário, ativa por plan_days() a partir de hoje.
        already_active = (
            sub.status in ('trial', 'active')
            and _to_utc_datetime(sub.expiry_date)
            and _to_utc_datetime(sub.expiry_date) > now
        )
        if not already_active:
            sub.plan        = 'pro'
            sub.status      = 'active'
            sub.expiry_date = now + timedelta(days=plan_days())
            current_app.logger.info(
                'Cartao autorizado — Pro ativado: user={} ate {}'.format(user_id, sub.expiry_date)
            )
        else:
            current_app.logger.info(
                'Cartao autorizado — usuario {} ja tem plano ativo ate {}, nao sobrescrito'.format(
                    user_id, sub.expiry_date)
            )
    elif mp_status == 'paused':
        sub.status = 'paused'
    elif mp_status == 'cancelled':
        sub.status = 'cancelled'

    db.session.commit()


def _process_payment(payment_id):
    """
    Processa pagamento — cobranças mensais do cartão e Pix único.
    approved  → ativa/estende Pro por plan_days() dias
    rejected/cancelled/refunded → marca como expirado (se não estava ativo)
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

    mp_status   = payment.get('status')
    mp_method   = payment.get('payment_method_id', '')
    user_id_str = payment.get('external_reference', '')
    payer_email = payment.get('payer', {}).get('email', '')
    amount      = payment.get('transaction_amount', 0)

    try:
        user_id = int(user_id_str)
    except (ValueError, TypeError):
        return

    user = db.session.get(User, user_id)
    if not user:
        return

    sub   = get_or_create_subscription(user)
    now = _utc_now()

    if mp_status == 'approved':
        base = _get_subscription_base_datetime(sub.expiry_date)
        sub.plan              = 'pro'
        sub.status            = 'active'
        sub.expiry_date       = base + timedelta(days=plan_days())
        sub.last_payment_date = now.date()
        sub.mp_payer_email    = payer_email
        current_app.logger.info(
            'Pagamento aprovado ({}) user={} R${} ate {}'.format(
                mp_method, user_id, amount, sub.expiry_date)
        )
    elif mp_status in ('rejected', 'cancelled', 'refunded', 'charged_back'):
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

@subscription_bp.route('/api/subscription/status')
@jwt_required
def subscription_status():
    user, err = _require_user()
    if err:
        return err
    sub = get_or_create_subscription(user)
    if sub.billing_provider == 'google_play' and sub.billing_purchase_token:
        try:
            _sync_google_play_subscription(sub)
            db.session.commit()
        except GooglePlayBillingError as exc:
            current_app.logger.warning(
                'Google Play sync falhou para user=%s: %s',
                user.id,
                exc,
            )
    assigned_coupon = _get_user_assigned_coupon(user)
    assigned_coupon_data = None
    if assigned_coupon:
        base_price = plan_price()
        discount_amount = (base_price * assigned_coupon.discount_pct) / 100
        final_price = max(1.0, base_price - discount_amount)
        assigned_coupon_data = {
            'code': assigned_coupon.code,
            'discount_pct': assigned_coupon.discount_pct,
            'original_price': round(base_price, 2),
            'final_price': round(final_price, 2),
            'source': 'admin_assigned',
        }
    data = sub.to_dict()
    data['assigned_coupon'] = assigned_coupon_data
    return jsonify(data)


@subscription_bp.route('/api/subscription/google-play/verify', methods=['POST'])
@jwt_required
def verify_google_play_subscription():
    user, err = _require_user()
    if err:
        return err

    data = request.get_json(silent=True) or {}
    purchase_token = str(
        data.get('purchase_token') or data.get('purchaseToken') or ''
    ).strip()
    product_id = str(
        data.get('product_id') or data.get('productId') or ''
    ).strip()
    package_name = str(
        data.get('package_name') or data.get('packageName') or ''
    ).strip() or google_play_package_name()

    if not purchase_token:
        return jsonify({'error': 'Purchase token nao informado.'}), 400
    if not product_id:
        return jsonify({'error': 'Produto do Google Play nao informado.'}), 400

    try:
        payload = fetch_subscription_purchase(
            purchase_token,
            package_name=package_name,
        )
        parsed = parse_google_play_subscription(
            payload,
            fallback_product_id=product_id,
        )
        parsed['purchase_token'] = purchase_token

        sub = get_or_create_subscription(user)
        _apply_google_play_subscription_state(sub, parsed)

        if (
            parsed.get('acknowledgement_state')
            != 'ACKNOWLEDGEMENT_STATE_ACKNOWLEDGED'
        ):
            acknowledge_google_play_subscription(
                parsed.get('product_id') or product_id,
                purchase_token,
                package_name=package_name,
            )

        db.session.commit()
        return jsonify({
            'ok': True,
            'subscription': sub.to_dict(),
            'google_play': {
                'state': parsed.get('state'),
                'product_id': parsed.get('product_id'),
                'auto_renewing': bool(parsed.get('auto_renewing')),
            },
        })
    except GooglePlayBillingError as exc:
        current_app.logger.error(
            'Google Play verify falhou para user=%s: %s',
            user.id,
            exc,
        )
        return jsonify({'error': str(exc)}), exc.status_code


@subscription_bp.route('/api/subscription/google-play/sync', methods=['POST'])
@jwt_required
def sync_google_play_subscription_route():
    user, err = _require_user()
    if err:
        return err

    sub = get_or_create_subscription(user)
    if sub.billing_provider != 'google_play' or not sub.billing_purchase_token:
        return jsonify({
            'error': 'Sua conta nao possui uma assinatura Google Play vinculada.',
        }), 400

    try:
        _sync_google_play_subscription(sub)
        db.session.commit()
        return jsonify({'ok': True, 'subscription': sub.to_dict()})
    except GooglePlayBillingError as exc:
        current_app.logger.error(
            'Google Play sync manual falhou para user=%s: %s',
            user.id,
            exc,
        )
        return jsonify({'error': str(exc)}), exc.status_code


# ── API: cancelar assinatura por cartão ──────────────────────────────────────

@subscription_bp.route('/api/subscription/cancel', methods=['POST'])
@jwt_required
def cancel_subscription():
    """Cancela o Preapproval no MP. Acesso continua até fim do período pago."""
    user, err = _require_user()
    if err:
        return err

    sub = get_or_create_subscription(user)
    billing_provider = getattr(sub, 'billing_provider', None)
    if billing_provider == 'google_play':
        return jsonify({
            'error': 'Assinaturas do Android devem ser gerenciadas pela Google Play.',
        }), 400
    recurring_id = str(sub.mp_subscription_id or '').strip()

    if sub.status == 'cancelled':
        return jsonify({'ok': True, 'already_cancelled': True}), 200

    if not recurring_id:
        return jsonify({'error': 'Sua conta nÃ£o tem uma assinatura recorrente para cancelar.'}), 400

    if not _is_recurring_subscription_id(recurring_id):
        return jsonify({'error': 'Seu plano atual nÃ£o possui renovaÃ§Ã£o automÃ¡tica para cancelar.'}), 400

    if not mp_access_token():
        return jsonify({'error': 'Pagamentos nao configurados.'}), 500

    try:
        r = requests.patch(
            '{}/preapproval/{}'.format(MP_API, recurring_id),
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


# ── Debug: diagnóstico de configuração (somente admin) ───────────────────────

@subscription_bp.route('/api/subscription/debug')
@jwt_required
def debug_config():
    user, err = _require_user()
    if err:
        return err
    if not user.is_admin:
        return jsonify({'error': 'Acesso negado'}), 403

    token  = mp_access_token()
    masked = (token[:10] + '...' + token[-4:]) if len(token) > 14 else ('VAZIO' if not token else '***')

    result = {
        'MP_ACCESS_TOKEN': masked,
        'token_presente':  bool(token),
        'token_prefixo':   token[:8] if token else 'N/A',
        'MP_SANDBOX':      is_sandbox(),
        'APP_URL':         app_url(),
        'PLAN_PRICE':      plan_price(),
        'PLAN_DAYS':       plan_days(),
    }

    try:
        r0 = requests.get('https://httpbin.org/get', timeout=5)
        result['rede_externa'] = 'OK (HTTP {})'.format(r0.status_code)
    except requests.exceptions.ConnectionError as e:
        result['rede_externa'] = 'BLOQUEADA — saida de rede do servidor indisponivel? Detalhe: {}'.format(str(e)[:150])
    except Exception as e:
        result['rede_externa'] = 'FALHOU: {}'.format(str(e)[:100])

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
                result['mp_user_id']    = me.get('id')
                result['mp_user_site']  = me.get('site_id')
                result['mp_user_email'] = me.get('email')
            else:
                result['mp_conexao_erro'] = r.text[:200]
        except requests.exceptions.ConnectionError as e:
            result['mp_conexao'] = 'BLOQUEADA: {}'.format(str(e)[:150])
        except Exception as e:
            result['mp_conexao'] = 'FALHOU: {}'.format(str(e)[:100])
    else:
        result['mp_conexao'] = 'Token ausente — nao testado'

    return jsonify(result)
