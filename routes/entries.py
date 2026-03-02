from flask import Blueprint, request, jsonify, current_app
from models import db, Entry

entries_bp = Blueprint('entries', __name__)


def _jwt_required():
    return current_app.jwt_required


def _current_user():
    return current_app.current_user()


@entries_bp.route('', methods=['GET'])
def list_entries():
    jwt_required = current_app.jwt_required

    @jwt_required
    def _inner():
        user = current_app.current_user()
        entries = (
            Entry.query
            .filter_by(user_id=user.id)
            .order_by(Entry.date.desc(), Entry.id.desc())
            .all()
        )
        return jsonify([e.to_dict() for e in entries])

    return _inner()


@entries_bp.route('', methods=['POST'])
def create_entry():
    jwt_required = current_app.jwt_required

    @jwt_required
    def _inner():
        user = current_app.current_user()
        data = request.get_json() or {}
        entry = Entry(
            user_id=user.id,
            date=data.get('date', ''),
            trip=float(data.get('trip', 0)),
            valor=float(data.get('valor', 0)),
            note=data.get('note', ''),
        )
        db.session.add(entry)
        db.session.commit()
        return jsonify(entry.to_dict()), 201

    return _inner()


@entries_bp.route('/<int:entry_id>', methods=['DELETE'])
def delete_entry(entry_id):
    jwt_required = current_app.jwt_required

    @jwt_required
    def _inner():
        user = current_app.current_user()
        entry = Entry.query.filter_by(id=entry_id, user_id=user.id).first()
        if not entry:
            return jsonify({'error': 'Registro não encontrado'}), 404
        db.session.delete(entry)
        db.session.commit()
        return jsonify({'ok': True})

    return _inner()
