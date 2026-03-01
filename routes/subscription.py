"""
routes/subscription.py — Assinaturas com Mercado Pago (Preapproval)

Fluxo:
  1. Usuário se cadastra → plano Free, SEM trial
  2. Clica em Assinar → cria Preapproval no MP com free_trial de 7 dias
  3. Cadastra cartão ou Pix no MP → trial de 7 dias ativado
  4. Após 7 dias, MP cobra R$ 12,90 automaticamente todo mês
  5. Webhook notifica o servidor e atualiza o banco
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
MP_WEBHOOK_SECRET = os.environ.get('MP_WEBHOOK_SECRET', '')
PLAN_PRICE        = float(os.environ.get('PLAN_PRICE', '12.90'))
PLAN_DAYS         = int(os.environ.get('PLAN_DAYS', '30'))
TRIAL_DAYS        = int(os.environ.get('TRIAL_DAYS', '7'))
APP_URL           = os.environ.get('APP_URL', 'http://localhost:5000')
MP_API            = 'https://api.mercadopago.com'


def mp_headers():
    return {
        'Authorization':     f'Bearer {MP_ACCESS_TOKEN}',
        'Content-Type':      'application/json',
        'X-Idempotency-Key': os.urandom(16).hex(),
    }


def get_or_create_subscription(user):
    """Garante registro de assinatura — padrão Free, sem trial."""
    sub = user.subscription
    if not sub:
        sub = Subscription(user_id=user.id, plan='free', status='free')
        db.session.add(sub)
        db.session.commit()
    return sub


# ── Páginas ────────────────────────────────────────────────────────────────────

@subscription_bp.route('/assinar')
def assinar():
    uid = session.get('user_id')
    if not uid:
        return redirect(url_for('login'))
    user = User.query.get(uid)
    sub  = get_or_create_subscription(user)
    return render_template('assinar.html', user=user, sub=sub,
                           price=PLAN_PRICE, trial_days=TRIAL_DAYS)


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


# ── API: criar Preapproval com trial ──────────────────────────────────────────

@subscription_bp.route('/api/subscription/create', methods=['POST'])
def create_payment():
    """
    Cria uma assinatura recorrente (Preapproval) no Mercado Pago.

    O plano inclui free_trial de TRIAL_DAYS dias:
    - O usuário cadastra o cartão hoje
    - Não é cobrado nada agora
    - Após TRIAL_DAYS dias, o MP cobra R$ 12,90 automaticamente
    - E continua cobrando todo mês

    O trial SÓ começa quando o usuário cadastra o cartão/método de pagamento.
    """
    uid = session.get('user_id')
    if not uid:
        return jsonify({'error': 'Não autenticado'}), 401

    user = User.query.get(uid)
    if not user:
        return jsonify({'error': 'Usuário não encontrado'}), 404

    if not MP_ACCESS_TOKEN:
        return jsonify({'error': 'MP_ACCESS_TOKEN não configurado'}), 500

    payload = {
        'reason': f'Moto Tracker Pro — {TRIAL_DAYS} dias grátis, depois R$ {PLAN_PRICE:.2f}/mês',
        'external_reference': str(user.id),
        'payer_email': user.email,
        'auto_recurring': {
            'frequency':          1,
            'frequency_type':     'months',
            'transaction_amount': PLAN_PRICE,
            'currency_id':        'BRL',
            # Trial gratuito: só começa ao cadastrar pagamento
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
            timeout=10,
        )
        r.raise_for_status()
        data = r.json()

        # Salva o ID do preapproval (status ainda 'pending' até cadastrar cartão)
        sub = get_or_create_subscription(user)
        sub.mp_subscription_id = data.get('id')
        db.session.commit()

        return jsonify({'init_point': data['init_point']})

    except requests.RequestException as e:
        body = getattr(getattr(e, 'response', None), 'text', '')
        current_app.logger.error(f'MP Preapproval error: {e} — {body}')
        return jsonify({'error': 'Erro ao criar assinatura. Tente novamente.'}), 500


# ── Webhook ────────────────────────────────────────────────────────────────────

@subscription_bp.route('/api/subscription/webhook', methods=['POST'])
def webhook():
    """
    MP notifica esta rota em dois casos:
      subscription_preapproval → mudança de status (authorized/paused/cancelled)
      payment                  → cobrança mensal processada (approved/rejected)
    """
    if MP_WEBHOOK_SECRET:
        sig_header = request.headers.get('x-signature', '')
        ts_header  = request.headers.get('x-request-id', '')
        if sig_header:
            parts    = dict(p.split('=', 1) for p in sig_header.split(',') if '=' in p)
            ts       = parts.get('ts', '')
            v1       = parts.get('v1', '')
            manifest = f'id:{request.args.get("data.id", "")};request-id:{ts_header};ts:{ts};'
            expected = hmac.new(
                MP_WEBHOOK_SECRET.encode(),
                manifest.encode(),
                hashlib.sha256
            ).hexdigest()
            if not hmac.compare_digest(expected, v1):
                current_app.logger.warning('Webhook MP: assinatura inválida')
                return jsonify({'ok': False}), 401

    data   = request.get_json(silent=True) or {}
    topic  = data.get('type', '')
    obj_id = data.get('data', {}).get('id')

    current_app.logger.info(f'MP Webhook: type={topic} id={obj_id}')

    if topic == 'subscription_preapproval':
        _process_preapproval(obj_id)
    elif topic == 'payment':
        _process_payment(obj_id)

    return jsonify({'ok': True}), 200


def _process_preapproval(preapproval_id):
    """
    Chamado quando o usuário cadastra (ou cancela) o método de pagamento.

    authorized → cartão cadastrado → ativa trial de TRIAL_DAYS dias
    paused     → cobrança falhou
    cancelled  → usuário cancelou
    """
    if not preapproval_id:
        return
    try:
        r = requests.get(f'{MP_API}/preapproval/{preapproval_id}',
                         headers=mp_headers(), timeout=10)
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
        return

    user = User.query.get(user_id)
    if not user:
        return

    sub = get_or_create_subscription(user)
    sub.mp_subscription_id = preapproval_id
    sub.mp_payer_email     = payer_email
    today = date.today()

    if mp_status == 'authorized':
        # Cartão cadastrado → ativa trial agora
        sub.plan        = 'pro'
        sub.status      = 'trial'
        sub.expiry_date = today + timedelta(days=TRIAL_DAYS)
        current_app.logger.info(f'Trial ativado: user={user_id} até {sub.expiry_date}')

    elif mp_status == 'paused':
        sub.status = 'paused'

    elif mp_status == 'cancelled':
        sub.status = 'cancelled'

    db.session.commit()


def _process_payment(payment_id):
    """
    Cobrança mensal processada pelo MP após o trial.

    approved → estende assinatura por mais PLAN_DAYS dias
    rejected/cancelled → marca como expirado
    """
    if not payment_id:
        return
    try:
        r = requests.get(f'{MP_API}/v1/payments/{payment_id}',
                         headers=mp_headers(), timeout=10)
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
        return

    user = User.query.get(user_id)
    if not user:
        return

    sub   = get_or_create_subscription(user)
    today = date.today()

    if mp_status == 'approved':
        base            = sub.expiry_date if (sub.expiry_date and sub.expiry_date > today) else today
        sub.plan              = 'pro'
        sub.status            = 'active'
        sub.expiry_date       = base + timedelta(days=PLAN_DAYS)
        sub.last_payment_date = today
        sub.mp_payer_email    = payer_email
        current_app.logger.info(f'Pagamento aprovado: user={user_id} até {sub.expiry_date}')

    elif mp_status in ('rejected', 'cancelled', 'refunded', 'charged_back'):
        sub.status = 'expired'
        current_app.logger.info(f'Pagamento falhou: user={user_id} status={mp_status}')

    db.session.commit()


# ── API: status ────────────────────────────────────────────────────────────────

@subscription_bp.route('/api/subscription/status')
def subscription_status():
    uid = session.get('user_id')
    if not uid:
        return jsonify({'error': 'Não autenticado'}), 401
    user = User.query.get(uid)
    if not user:
        return jsonify({'error': 'Não encontrado'}), 404
    sub = get_or_create_subscription(user)
    return jsonify(sub.to_dict())


# ── Admin: ativar manualmente ──────────────────────────────────────────────────

@subscription_bp.route('/api/admin/subscription/activate', methods=['POST'])
def admin_activate():
    uid   = session.get('user_id')
    admin = User.query.get(uid) if uid else None
    if not admin or not admin.is_admin:
        return jsonify({'error': 'Acesso negado'}), 403

    data      = request.get_json()
    target_id = data.get('user_id')
    days      = int(data.get('days', PLAN_DAYS))

    target = User.query.get(target_id)
    if not target:
        return jsonify({'error': 'Usuário não encontrado'}), 404

    sub   = get_or_create_subscription(target)
    today = date.today()
    base  = sub.expiry_date if (sub.expiry_date and sub.expiry_date > today) else today
    sub.plan        = 'pro'
    sub.status      = 'active'
    sub.expiry_date = base + timedelta(days=days)
    db.session.commit()

    return jsonify({'ok': True, 'expiry_date': sub.expiry_date.isoformat()})
