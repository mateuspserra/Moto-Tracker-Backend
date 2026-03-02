"""
routes/subscription.py — Gateway completo Mercado Pago (Preapproval / Assinatura Recorrente)

Fluxo completo:
  1. Usuário clica em Assinar → POST /api/subscription/create
  2. Backend cria Preapproval no MP com free_trial de TRIAL_DAYS dias
  3. Retorna init_point (prod) ou sandbox_init_point (sandbox)
  4. Usuário é redirecionado para o checkout do MP
  5. Usuário cadastra cartão → MP notifica via webhook (authorized)
  6. Backend ativa trial por TRIAL_DAYS dias
  7. Após trial, MP cobra R$ PLAN_PRICE/mês → webhook (payment approved)
  8. Backend estende assinatura por PLAN_DAYS dias
  9. Se cancelar → webhook (cancelled) → marca como cancelado

Webhook aceita dois formatos:
  - IPN antigo: GET/POST com query string ?topic=...&id=...
  - Notifications v2: POST JSON com {"type": "...", "data": {"id": "..."}}
"""

import os
import hmac
import hashlib
import requests
from datetime import date, timedelta
from flask import (Blueprint, jsonify, request, session,
                   redirect, url_for, render_template, current_app)
from models import db, User, Subscription

subscription_bp = Blueprint('subscription', __name__)

MP_ACCESS_TOKEN   = os.environ.get('MP_ACCESS_TOKEN', '')
MP_PUBLIC_KEY     = os.environ.get('MP_PUBLIC_KEY', '')
MP_WEBHOOK_SECRET = os.environ.get('MP_WEBHOOK_SECRET', '')
PLAN_PRICE        = float(os.environ.get('PLAN_PRICE', '12.90'))
PLAN_DAYS         = int(os.environ.get('PLAN_DAYS', '30'))
TRIAL_DAYS        = int(os.environ.get('TRIAL_DAYS', '7'))
APP_URL           = os.environ.get('APP_URL', 'http://localhost:5000').rstrip('/')
MP_SANDBOX        = os.environ.get('MP_SANDBOX', 'false').lower() == 'true'
MP_API            = 'https://api.mercadopago.com'


def mp_headers():
    return {
        'Authorization':     f'Bearer {MP_ACCESS_TOKEN}',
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


# ── Paginas ────────────────────────────────────────────────────────────────────

@subscription_bp.route('/assinar')
def assinar():
    uid = session.get('user_id')
    if not uid:
        return redirect(url_for('login'))
    user = User.query.get(uid)
    sub  = get_or_create_subscription(user)
    return render_template('assinar.html', user=user, sub=sub,
                           price=PLAN_PRICE, trial_days=TRIAL_DAYS,
                           is_sandbox=MP_SANDBOX)


@subscription_bp.route('/assinar/sucesso')
def assinar_sucesso():
    uid = session.get('user_id')
    if not uid:
        return redirect(url_for('login'))
    user = User.query.get(uid)
    sub  = get_or_create_subscription(user)
    return render_template('assinar_sucesso.html', user=user, sub=sub,
                           trial_days=TRIAL_DAYS)


@subscription_bp.route('/assinar/cancelado')
def assinar_cancelado():
    return redirect(url_for('subscription.assinar') + '?msg=cancelado')


# ── API: criar Preapproval ─────────────────────────────────────────────────────

@subscription_bp.route('/api/subscription/create', methods=['POST'])
def create_payment():
    uid = session.get('user_id')
    if not uid:
        return jsonify({'error': 'Nao autenticado'}), 401

    user = User.query.get(uid)
    if not user:
        return jsonify({'error': 'Usuario nao encontrado'}), 404

    if not MP_ACCESS_TOKEN:
        return jsonify({'error': 'Pagamentos nao configurados. Contate o suporte.'}), 500

    sub = get_or_create_subscription(user)

    payload = {
        'reason': f'Moto Tracker Pro — {TRIAL_DAYS} dias gratis, depois R$ {PLAN_PRICE:.2f}/mes',
        'external_reference': str(user.id),
        'payer_email': user.email,
        'auto_recurring': {
            'frequency':          1,
            'frequency_type':     'months',
            'transaction_amount': PLAN_PRICE,
            'currency_id':        'BRL',
            'free_trial': {
                'frequency':      TRIAL_DAYS,
                'frequency_type': 'days',
            },
        },
        'back_url':         f'{APP_URL}/assinar/sucesso',
        'notification_url': f'{APP_URL}/api/subscription/webhook',
        'status':           'pending',
    }

    try:
        r = requests.post(
            f'{MP_API}/preapproval',
            json=payload,
            headers=mp_headers(),
            timeout=15,
        )
        r.raise_for_status()
        data = r.json()

        sub.mp_subscription_id = data.get('id')
        db.session.commit()

        # Sandbox usa sandbox_init_point; producao usa init_point
        if MP_SANDBOX:
            checkout_url = data.get('sandbox_init_point') or data.get('init_point')
        else:
            checkout_url = data.get('init_point')

        current_app.logger.info(
            f'Preapproval criado: id={data.get("id")} user={user.id} sandbox={MP_SANDBOX}'
        )
        return jsonify({'init_point': checkout_url, 'preapproval_id': data.get('id')})

    except requests.HTTPError as e:
        body = e.response.text if e.response else ''
        current_app.logger.error(f'MP Preapproval HTTPError: {e} — {body}')
        if e.response is not None and e.response.status_code == 401:
            return jsonify({'error': 'Credenciais do Mercado Pago invalidas.'}), 500
        return jsonify({'error': 'Erro ao criar assinatura. Tente novamente.'}), 500
    except requests.Timeout:
        return jsonify({'error': 'Timeout ao conectar com Mercado Pago. Tente novamente.'}), 500
    except requests.RequestException as e:
        current_app.logger.error(f'MP Preapproval RequestException: {e}')
        return jsonify({'error': 'Erro de conexao. Tente novamente.'}), 500


# ── Webhook ────────────────────────────────────────────────────────────────────

@subscription_bp.route('/api/subscription/webhook', methods=['GET', 'POST'])
def webhook():
    """
    Aceita dois formatos de notificacao do MP:
    - IPN legado: query string ?topic=...&id=...
    - Notifications v2: POST JSON {"type": "...", "data": {"id": "..."}}
    """
    # Validacao de assinatura (opcional, se MP_WEBHOOK_SECRET estiver configurado)
    if MP_WEBHOOK_SECRET and request.method == 'POST':
        sig_header = request.headers.get('x-signature', '')
        req_id     = request.headers.get('x-request-id', '')
        if sig_header:
            parts    = dict(p.split('=', 1) for p in sig_header.split(',') if '=' in p)
            ts       = parts.get('ts', '')
            v1       = parts.get('v1', '')
            data_id  = request.args.get('data.id', '')
            manifest = f'id:{data_id};request-id:{req_id};ts:{ts};'
            expected = hmac.new(
                MP_WEBHOOK_SECRET.encode(),
                manifest.encode(),
                hashlib.sha256
            ).hexdigest()
            if not hmac.compare_digest(expected, v1):
                current_app.logger.warning('Webhook MP: assinatura invalida')
                return jsonify({'ok': False}), 401

    # Detecta formato
    topic  = request.args.get('topic', '') or request.args.get('type', '')
    obj_id = request.args.get('id', '')

    body = request.get_json(silent=True) or {}
    if not topic and body:
        topic  = body.get('type', '')
        obj_id = str(body.get('data', {}).get('id', ''))

    current_app.logger.info(f'MP Webhook: topic={topic!r} id={obj_id!r}')

    if topic in ('subscription_preapproval', 'preapproval'):
        _process_preapproval(obj_id)
    elif topic == 'payment':
        _process_payment(obj_id)
    # outros topics (merchant_order etc) sao ignorados silenciosamente

    return jsonify({'ok': True}), 200


# ── Handlers internos ──────────────────────────────────────────────────────────

def _process_preapproval(preapproval_id):
    if not preapproval_id:
        return
    try:
        r = requests.get(
            f'{MP_API}/preapproval/{preapproval_id}',
            headers=mp_headers(), timeout=10
        )
        r.raise_for_status()
        pa = r.json()
    except Exception as e:
        current_app.logger.error(f'Erro ao consultar preapproval {preapproval_id}: {e}')
        return

    mp_status   = pa.get('status')
    user_id_str = pa.get('external_reference', '')
    payer_email = pa.get('payer_email', '')

    try:
        user_id = int(user_id_str)
    except (ValueError, TypeError):
        current_app.logger.warning(f'external_reference invalido: {user_id_str!r}')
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
        sub.expiry_date = today + timedelta(days=TRIAL_DAYS)
        current_app.logger.info(f'Trial ativado: user={user_id} ate {sub.expiry_date}')
    elif mp_status == 'paused':
        sub.status = 'paused'
        current_app.logger.info(f'Assinatura pausada: user={user_id}')
    elif mp_status == 'cancelled':
        sub.status = 'cancelled'
        current_app.logger.info(f'Assinatura cancelada: user={user_id}')

    db.session.commit()


def _process_payment(payment_id):
    if not payment_id:
        return
    try:
        r = requests.get(
            f'{MP_API}/v1/payments/{payment_id}',
            headers=mp_headers(), timeout=10
        )
        r.raise_for_status()
        payment = r.json()
    except Exception as e:
        current_app.logger.error(f'Erro ao consultar pagamento {payment_id}: {e}')
        return

    mp_status   = payment.get('status')
    user_id_str = payment.get('external_reference', '')
    payer_email = payment.get('payer', {}).get('email', '')

    try:
        user_id = int(user_id_str)
    except (ValueError, TypeError):
        current_app.logger.warning(f'external_reference invalido no pagamento: {user_id_str!r}')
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
        sub.expiry_date       = base + timedelta(days=PLAN_DAYS)
        sub.last_payment_date = today
        sub.mp_payer_email    = payer_email
        current_app.logger.info(
            f'Pagamento aprovado: user={user_id} R${payment.get("transaction_amount")} ate {sub.expiry_date}'
        )
    elif mp_status in ('rejected', 'cancelled', 'refunded', 'charged_back'):
        sub.status = 'expired'
        current_app.logger.info(
            f'Pagamento falhou: user={user_id} status={mp_status} detalhe={payment.get("status_detail","")}'
        )
    elif mp_status == 'pending':
        current_app.logger.info(f'Pagamento pendente: user={user_id}')

    db.session.commit()


# ── API: status ────────────────────────────────────────────────────────────────

@subscription_bp.route('/api/subscription/status')
def subscription_status():
    uid = session.get('user_id')
    if not uid:
        return jsonify({'error': 'Nao autenticado'}), 401
    user = User.query.get(uid)
    if not user:
        return jsonify({'error': 'Nao encontrado'}), 404
    sub = get_or_create_subscription(user)
    return jsonify(sub.to_dict())


# ── API: cancelar assinatura ───────────────────────────────────────────────────

@subscription_bp.route('/api/subscription/cancel', methods=['POST'])
def cancel_subscription():
    """Cancela a assinatura no MP. Acesso continua ate fim do periodo pago."""
    uid = session.get('user_id')
    if not uid:
        return jsonify({'error': 'Nao autenticado'}), 401

    user = User.query.get(uid)
    if not user:
        return jsonify({'error': 'Usuario nao encontrado'}), 404

    sub = get_or_create_subscription(user)

    if not sub.mp_subscription_id:
        return jsonify({'error': 'Nenhuma assinatura ativa encontrada.'}), 400

    if not MP_ACCESS_TOKEN:
        return jsonify({'error': 'Pagamentos nao configurados.'}), 500

    try:
        r = requests.patch(
            f'{MP_API}/preapproval/{sub.mp_subscription_id}',
            json={'status': 'cancelled'},
            headers=mp_headers(),
            timeout=10,
        )
        r.raise_for_status()
        sub.status = 'cancelled'
        db.session.commit()
        current_app.logger.info(f'Cancelamento pelo usuario: user={user.id}')
        return jsonify({'ok': True})

    except requests.HTTPError as e:
        body = e.response.text if e.response else ''
        current_app.logger.error(f'Erro ao cancelar no MP: {e} — {body}')
        return jsonify({'error': 'Erro ao cancelar. Tente novamente.'}), 500
    except requests.RequestException as e:
        current_app.logger.error(f'Erro de conexao ao cancelar: {e}')
        return jsonify({'error': 'Erro de conexao. Tente novamente.'}), 500


# ── Admin: ativar Pro manualmente ─────────────────────────────────────────────

@subscription_bp.route('/api/admin/subscription/activate', methods=['POST'])
def admin_activate():
    uid   = session.get('user_id')
    admin = User.query.get(uid) if uid else None
    if not admin or not admin.is_admin:
        return jsonify({'error': 'Acesso negado'}), 403

    data      = request.get_json() or {}
    target_id = data.get('user_id')
    days      = int(data.get('days', PLAN_DAYS))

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
        f'Admin {admin.email} ativou Pro para {target.email} por {days} dias'
    )
    return jsonify({'ok': True, 'expiry_date': sub.expiry_date.isoformat()})


# ── Admin: revogar Pro ────────────────────────────────────────────────────────

@subscription_bp.route('/api/admin/subscription/revoke', methods=['POST'])
def admin_revoke():
    uid   = session.get('user_id')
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

    current_app.logger.info(f'Admin {admin.email} revogou Pro de {target.email}')
    return jsonify({'ok': True})
