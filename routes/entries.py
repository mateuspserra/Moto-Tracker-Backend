from flask import Blueprint, jsonify, request, session
from models import db, Entry, User

entries_bp = Blueprint('entries', __name__)

def get_uid():
    return session.get('user_id')

def is_admin():
    u = User.query.get(get_uid())
    return u and u.is_admin

@entries_bp.route('', methods=['GET'])
def get_entries():
    uid = get_uid()
    # Admin pode ver todos passando ?user_id=X
    target = request.args.get('user_id', type=int)
    if is_admin() and target:
        entries = Entry.query.filter_by(user_id=target).order_by(Entry.date.desc()).all()
    else:
        entries = Entry.query.filter_by(user_id=uid).order_by(Entry.date.desc()).all()
    return jsonify([e.to_dict() for e in entries])

@entries_bp.route('', methods=['POST'])
def add_entry():
    uid  = get_uid()
    data = request.get_json()
    date  = data.get('date')
    valor = float(data.get('valor', 0))
    trip  = float(data.get('trip', 0))
    if not date or valor < 0:
        return jsonify({'error': 'Dados inválidos'}), 400
    entry = Entry(user_id=uid, date=date, valor=valor, km=trip, trip=trip)
    db.session.add(entry)
    db.session.commit()
    return jsonify(entry.to_dict()), 201

@entries_bp.route('/<int:entry_id>', methods=['DELETE'])
def delete_entry(entry_id):
    uid   = get_uid()
    entry = Entry.query.get_or_404(entry_id)
    if entry.user_id != uid and not is_admin():
        return jsonify({'error': 'Acesso negado'}), 403
    db.session.delete(entry)
    db.session.commit()
    return jsonify({'ok': True})
