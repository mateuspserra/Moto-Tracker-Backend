"""
routes/entries.py — API de registros de corridas

GET  /api/entries        → lista todos os registros
POST /api/entries        → cria novo registro
DELETE /api/entries/<id> → remove registro
"""

from flask import Blueprint, jsonify, request
from models import db, Entry

entries_bp = Blueprint('entries', __name__)


@entries_bp.route('', methods=['GET'])
def get_entries():
    """Retorna todos os registros ordenados por data decrescente."""
    entries = Entry.query.order_by(Entry.date.desc()).all()
    return jsonify([e.to_dict() for e in entries])


@entries_bp.route('', methods=['POST'])
def add_entry():
    """
    Cria novo registro.
    Body JSON: { date, valor, trip }
    """
    data  = request.get_json()
    date  = data.get('date')
    valor = float(data.get('valor', 0))
    trip  = float(data.get('trip', 0))

    if not date or valor < 0:
        return jsonify({'error': 'Dados inválidos'}), 400

    entry = Entry(date=date, valor=valor, km=trip, trip=trip)
    db.session.add(entry)
    db.session.commit()
    return jsonify(entry.to_dict()), 201


@entries_bp.route('/<int:entry_id>', methods=['DELETE'])
def delete_entry(entry_id):
    """Remove um registro pelo ID."""
    entry = Entry.query.get_or_404(entry_id)
    db.session.delete(entry)
    db.session.commit()
    return jsonify({'ok': True})
