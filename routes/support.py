"""
routes/support.py — Rotas para o Sistema de Tickets de Suporte
Lida com a criação de chamados pelo usuário (mobile app) e leitura do inbox.
"""

from flask import Blueprint, request, jsonify
from datetime import datetime
from models import db, User, SupportTicket, TicketMessage
from auth import jwt_required, current_user

support_bp = Blueprint('support_bp', __name__)


@support_bp.route('/api/support/tickets', methods=['POST'])
@jwt_required
def create_ticket():
    """(MOBILE APP) Cria um novo ticket de suporte"""
    user = current_user()
    data    = request.json or {}
    subject = data.get('subject', '').strip()
    message = data.get('message', '').strip()
    device  = data.get('device_info', '')

    if not subject or not message:
        return jsonify({'error': 'Assunto e mensagem são obrigatórios'}), 400

    # Cria o Ticket
    t = SupportTicket(
        user_id=user.id,
        subject=subject,
        status='open',
        device_info=device
    )
    db.session.add(t)
    db.session.flush() # Para pegar o t.id

    # Cria a primeira mensagem do fluxo
    msg = TicketMessage(
        ticket_id=t.id,
        sender='user',
        message=message
    )
    db.session.add(msg)
    db.session.commit()

    return jsonify({'ok': True, 'ticket_id': t.id})


@support_bp.route('/api/support/tickets', methods=['GET'])
@jwt_required
def get_user_tickets():
    """(MOBILE APP) Lista os tickets do próprio usuário logado"""
    user = current_user()
    tickets = SupportTicket.query.filter_by(user_id=user.id).order_by(SupportTicket.created_at.desc()).all()
    
    res = []
    for t in tickets:
        data = t.to_dict()
        # Anexa todas as mensagens do ticket
        data['messages'] = [m.to_dict() for m in t.messages]
        res.append(data)
        
    return jsonify({'ok': True, 'tickets': res})


@support_bp.route('/api/support/tickets/<int:ticket_id>/reply', methods=['POST'])
@jwt_required
def reply_ticket_user(ticket_id):
    """(MOBILE APP) Usuário envia uma réplica para um chamado em andamento"""
    user = current_user()
    data = request.json or {}
    msg_text = data.get('message', '').strip()
    if not msg_text:
        return jsonify({'error': 'Mensagem inválida'}), 400

    t = SupportTicket.query.filter_by(id=ticket_id, user_id=user.id).first()
    if not t:
        return jsonify({'error': 'Chamado não encontrado'}), 404

    msg = TicketMessage(
        ticket_id=t.id,
        sender='user',
        message=msg_text
    )
    
    # Se estava com status replied (admin respondeu), usuário respondendo reabre (open).
    if t.status == 'replied':
        t.status = 'open'

    # Se estava closed, o app geralmente não deixará enviar reply (somente em tickets não-closed).
    # Caso aconteça, não iremos forçar aqui - a UI que deve bloquear.

    db.session.add(msg)
    db.session.commit()

    return jsonify({'ok': True, 'message': msg.to_dict()})


@support_bp.route('/api/support/tickets/<int:ticket_id>', methods=['DELETE'])
@jwt_required
def delete_ticket(ticket_id):
    """(MOBILE APP) Usuário encerra/deleta um ticket aberto próprio"""
    user = current_user()
    t = SupportTicket.query.filter_by(id=ticket_id, user_id=user.id).first()
    if not t:
        return jsonify({'error': 'Chamado não encontrado'}), 404
    if t.status == 'closed':
        return jsonify({'error': 'Chamado já está encerrado'}), 400

    # Marca como fechado em vez de deletar — preserva histórico para o suporte
    t.status = 'closed'
    db.session.commit()
    return jsonify({'ok': True})
