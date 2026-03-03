"""
routes/whatsapp.py — Verificacao de telefone via WhatsApp (Twilio)

Fluxo:
  1. POST /api/auth/whatsapp/send   -> valida numero, verifica unicidade, envia OTP
  2. POST /api/auth/whatsapp/verify -> valida OTP, retorna phone_token
  3. /api/auth/register exige phone_token valido para concluir o cadastro
"""

import os
import random
import string
import hashlib
from datetime import datetime, timezone, timedelta
from flask import Blueprint, request, jsonify, current_app

whatsapp_bp = Blueprint('whatsapp', __name__)

OTP_EXPIRY_MINUTES = 10


def _twilio_client():
    from twilio.rest import Client
    sid   = os.environ.get('TWILIO_ACCOUNT_SID', '')
    token = os.environ.get('TWILIO_AUTH_TOKEN', '')
    if not sid or not token:
        raise RuntimeError('TWILIO_ACCOUNT_SID e TWILIO_AUTH_TOKEN nao configurados.')
    return Client(sid, token)


def _normalize_phone(phone: str) -> str:
    digits = ''.join(c for c in phone if c.isdigit())
    if phone.strip().startswith('+'):
        return '+' + digits
    if len(digits) in (10, 11):
        return '+55' + digits
    if len(digits) == 13 and digits.startswith('55'):
        return '+' + digits
    return '+55' + digits


def _generate_otp() -> str:
    return ''.join(random.choices(string.digits, k=6))


def _make_token(phone: str, code: str) -> str:
    secret = os.environ.get('SECRET_KEY', 'dev-secret')
    raw = f"{phone}:{code}:{secret}:verified"
    return hashlib.sha256(raw.encode()).hexdigest()


@whatsapp_bp.route('/api/auth/whatsapp/send', methods=['POST'])
def send_otp():
    from models import db, PhoneVerification, PhoneNumber

    data  = request.get_json() or {}
    phone = data.get('phone', '').strip()

    if not phone:
        return jsonify({'error': 'Informe o numero de telefone.'}), 400

    phone = _normalize_phone(phone)

    # Numero ja vinculado a outra conta?
    if PhoneNumber.query.filter_by(phone=phone).first():
        return jsonify({'error': 'Este numero ja esta cadastrado em outra conta.'}), 409

    # Remove OTPs anteriores do mesmo numero
    PhoneVerification.query.filter_by(phone=phone).delete()
    db.session.flush()

    code       = _generate_otp()
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=OTP_EXPIRY_MINUTES)

    verification = PhoneVerification(
        phone      = phone,
        code       = code,
        expires_at = expires_at,
        verified   = False,
    )
    db.session.add(verification)
    db.session.commit()

    try:
        client   = _twilio_client()
        from_num = os.environ.get('TWILIO_WHATSAPP_NUMBER', 'whatsapp:+14155238886')
        client.messages.create(
            from_ = from_num,
            to    = f'whatsapp:{phone}',
            body  = (
                f'*Moto Tracker* - Seu codigo de verificacao:\n\n'
                f'*{code}*\n\n'
                f'Valido por {OTP_EXPIRY_MINUTES} minutos. Nao compartilhe este codigo.'
            ),
        )
        current_app.logger.info(f'[WHATSAPP] OTP enviado para {phone}')
    except Exception as e:
        current_app.logger.error(f'[WHATSAPP] Erro ao enviar para {phone}: {e}')
        return jsonify({'error': 'Nao foi possivel enviar o codigo. Verifique o numero e tente novamente.'}), 502

    return jsonify({'ok': True})


@whatsapp_bp.route('/api/auth/whatsapp/verify', methods=['POST'])
def verify_otp():
    from models import db, PhoneVerification

    data  = request.get_json() or {}
    phone = _normalize_phone(data.get('phone', '').strip())
    code  = data.get('code', '').strip()

    if not phone or not code:
        return jsonify({'error': 'Informe o numero e o codigo.'}), 400

    now          = datetime.now(timezone.utc)
    verification = PhoneVerification.query.filter_by(
        phone    = phone,
        code     = code,
        verified = False,
    ).order_by(PhoneVerification.created_at.desc()).first()

    if not verification:
        return jsonify({'error': 'Codigo incorreto. Verifique e tente novamente.'}), 400

    exp = verification.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if exp < now:
        return jsonify({'error': 'Codigo expirado. Solicite um novo codigo.'}), 400

    token = _make_token(phone, code)
    verification.verified = True
    verification.token    = token
    db.session.commit()

    return jsonify({'ok': True, 'phone_token': token})
