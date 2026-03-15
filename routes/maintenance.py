"""
routes/maintenance.py — Historico de trocas de pecas (MaintenanceLog)
Rotas: GET /api/maintenance  |  POST /api/maintenance  |  DELETE /api/maintenance/<id>
"""

from flask import Blueprint, request, jsonify, current_app
from models import db, MaintenanceLog

maintenance_bp = Blueprint('maintenance', __name__)


@maintenance_bp.route('', methods=['GET'])
def list_maintenance():
    jwt_required = current_app.jwt_required

    @jwt_required
    def _inner():
        user  = current_app.current_user()
        limit = request.args.get('limit', type=int)
        page  = request.args.get('page',  type=int, default=1)
        part_id = request.args.get('part_id', type=int)

        q = (
            MaintenanceLog.query
            .filter_by(user_id=user.id)
            .order_by(MaintenanceLog.date.desc(), MaintenanceLog.id.desc())
        )

        if part_id:
            q = q.filter_by(part_id=part_id)

        if limit:
            offset = (page - 1) * limit
            total  = q.count()
            logs   = q.offset(offset).limit(limit).all()
            return jsonify({
                'data':  [l.to_dict() for l in logs],
                'total': total,
                'page':  page,
                'limit': limit,
            })

        return jsonify([l.to_dict() for l in q.all()])

    return _inner()


@maintenance_bp.route('', methods=['POST'])
def create_maintenance():
    jwt_required = current_app.jwt_required

    @jwt_required
    def _inner():
        user = current_app.current_user()
        data = request.get_json() or {}

        part_name   = data.get('part_name', '').strip()
        km_odometro = float(data.get('km_odometro', 0))
        km_rodado   = float(data.get('km_rodado', 0))
        custo       = float(data.get('custo', 0))
        note        = data.get('note', '')
        date        = data.get('date', '')
        part_id     = data.get('part_id')

        if not part_name or not date:
            return jsonify({'error': 'part_name e date sao obrigatorios'}), 400

        log = MaintenanceLog(
            user_id     = user.id,
            part_id     = part_id,
            part_name   = part_name,
            km_odometro = km_odometro,
            km_rodado   = km_rodado,
            custo       = custo,
            note        = note,
            date        = date,
        )
        db.session.add(log)
        db.session.commit()
        return jsonify(log.to_dict()), 201

    return _inner()


@maintenance_bp.route('/<int:log_id>', methods=['DELETE'])
def delete_maintenance(log_id):
    jwt_required = current_app.jwt_required

    @jwt_required
    def _inner():
        user = current_app.current_user()
        log  = MaintenanceLog.query.filter_by(id=log_id, user_id=user.id).first()
        if not log:
            return jsonify({'error': 'Registro nao encontrado'}), 404
        db.session.delete(log)
        db.session.commit()
        return jsonify({'ok': True})

    return _inner()
