from datetime import date as date_type
from flask import Blueprint, request, jsonify
from models import db, Entry
from auth import jwt_required, current_user
from schemas import safe_float, parse_date

entries_bp = Blueprint('entries', __name__)


def _parse_entry_date(value: str, required: bool = True):
    """Converte string AAAA-MM-DD para date. Levanta ValueError se inválida."""
    s = parse_date(value, required=required, label='date')
    if not s:
        return None
    return date_type.fromisoformat(s)


@entries_bp.route('', methods=['GET'])
@jwt_required
def list_entries():
    user  = current_user()
    limit = request.args.get('limit', type=int)
    page  = request.args.get('page',  type=int, default=1)

    q = (
        Entry.query
        .filter_by(user_id=user.id)
        .order_by(Entry.date.desc(), Entry.id.desc())
    )

    if limit:
        offset  = (page - 1) * limit
        total   = q.count()
        entries = q.offset(offset).limit(limit).all()
        return jsonify({
            'data':  [e.to_dict() for e in entries],
            'total': total,
            'page':  page,
            'limit': limit,
        })

    return jsonify([e.to_dict() for e in q.all()])


@entries_bp.route('/<int:entry_id>', methods=['GET'])
@jwt_required
def get_entry(entry_id):
    user = current_user()
    entry = Entry.query.filter_by(id=entry_id, user_id=user.id).first()
    if not entry:
        return jsonify({'error': 'Registro nao encontrado'}), 404
    return jsonify(entry.to_dict())


@entries_bp.route('', methods=['POST'])
@jwt_required
def create_entry():
    user = current_user()
    data = request.get_json() or {}

    try:
        entry_date = _parse_entry_date(data.get('date', ''), required=True)
        trip       = safe_float(data.get('trip',  0), label='trip')
        valor      = safe_float(data.get('valor', 0), label='valor')
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400

    note  = str(data.get('note', '') or '')[:300]

    entry = Entry(
        user_id=user.id,
        date=entry_date,
        trip=trip,
        valor=valor,
        note=note,
    )
    db.session.add(entry)
    db.session.commit()
    return jsonify(entry.to_dict()), 201


@entries_bp.route('/<int:entry_id>', methods=['PUT'])
@jwt_required
def update_entry(entry_id):
    user  = current_user()
    entry = Entry.query.filter_by(id=entry_id, user_id=user.id).first()
    if not entry:
        return jsonify({'error': 'Registro não encontrado'}), 404

    data = request.get_json() or {}

    try:
        if 'date'  in data:
            entry.date  = _parse_entry_date(data['date'], required=True)
        if 'trip'  in data:
            entry.trip  = safe_float(data['trip'],  label='trip')
        if 'valor' in data:
            entry.valor = safe_float(data['valor'], label='valor')
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400

    if 'note' in data:
        entry.note = str(data['note'] or '')[:300]

    db.session.commit()
    return jsonify(entry.to_dict())


@entries_bp.route('/<int:entry_id>', methods=['DELETE'])
@jwt_required
def delete_entry(entry_id):
    user  = current_user()
    entry = Entry.query.filter_by(id=entry_id, user_id=user.id).first()
    if not entry:
        return jsonify({'error': 'Registro não encontrado'}), 404
    db.session.delete(entry)
    db.session.commit()
    return jsonify({'ok': True})
