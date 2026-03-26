"""
routes/maintenance.py — Histórico de trocas de peças (MaintenanceLog)
                      + endpoint /alerts para cálculo server-side de peças em alerta.

Rotas:
  GET  /api/maintenance          — lista histórico (paginável)
  POST /api/maintenance          — registra troca manual
  DELETE /api/maintenance/<id>   — remove um registro
  GET  /api/maintenance/alerts   — calcula alertas de manutenção no servidor
                                   (elimina o duplo-fetch de entries + parts no app)
"""

from datetime import date as date_type
from flask import Blueprint, request, jsonify
from sqlalchemy import func
from models import db, MaintenanceLog, Part, Entry
from auth import jwt_required, current_user
from schemas import safe_float, parse_date

maintenance_bp = Blueprint('maintenance', __name__)


# ─────────────────────────────────────────────────────────────────────────────
# GET /api/maintenance/alerts
# Calculado inteiramente no servidor para evitar o duplo fetch de entries+parts
# que o App.js fazia a cada 5 min. Retorna count, total_km_app e a lista
# completa de peças com campos extras: pct, rodado, alerting.
# ─────────────────────────────────────────────────────────────────────────────

@maintenance_bp.route('/alerts', methods=['GET'])
@jwt_required
def maintenance_alerts():
    user = current_user()

    # Soma de todos os km registrados no app (entries.trip)
    total_km_app = (
        db.session.query(func.sum(Entry.trip))
        .filter(Entry.user_id == user.id)
        .scalar()
    ) or 0.0

    parts = Part.query.filter_by(user_id=user.id).order_by(Part.id.asc()).all()

    alert_count = 0
    parts_data  = []

    for part in parts:
        if part.interval_km and part.interval_km > 0:
            rodado   = max(0.0, total_km_app - (part.km_app_at_troca or 0.0))
            pct      = min(round((rodado / part.interval_km) * 100), 100)
            warn_pct = part.warn_pct or 20
            alerting = pct >= (100 - warn_pct)
            if alerting:
                alert_count += 1
        else:
            rodado   = 0.0
            pct      = 0
            warn_pct = part.warn_pct or 20
            alerting = False

        entry = part.to_dict()
        entry['pct']      = pct
        entry['rodado']   = rodado
        entry['alerting'] = alerting
        parts_data.append(entry)

    return jsonify({
        'count':        alert_count,
        'total_km_app': total_km_app,
        'parts':        parts_data,
    })


# ─────────────────────────────────────────────────────────────────────────────
# GET /api/maintenance
# ─────────────────────────────────────────────────────────────────────────────

@maintenance_bp.route('', methods=['GET'])
@jwt_required
def list_maintenance():
    user    = current_user()
    limit   = request.args.get('limit',   type=int)
    page    = request.args.get('page',    type=int, default=1)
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
            'data':  [log.to_dict() for log in logs],
            'total': total,
            'page':  page,
            'limit': limit,
        })

    return jsonify([log.to_dict() for log in q.all()])


# ─────────────────────────────────────────────────────────────────────────────
# POST /api/maintenance
# ─────────────────────────────────────────────────────────────────────────────

@maintenance_bp.route('', methods=['POST'])
@jwt_required
def create_maintenance():
    user = current_user()
    data = request.get_json() or {}

    part_name = str(data.get('part_name', '')).strip()
    if not part_name:
        return jsonify({'error': 'part_name é obrigatório'}), 400

    try:
        raw_date    = parse_date(data.get('date', ''), required=True, label='date')
        km_odometro = safe_float(data.get('km_odometro', 0), label='km_odometro')
        km_rodado   = safe_float(data.get('km_rodado',   0), label='km_rodado')
        custo       = safe_float(data.get('custo',       0), label='custo')
        log_date    = date_type.fromisoformat(raw_date)
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400

    note    = str(data.get('note',    '') or '')[:300]
    part_id = data.get('part_id')

    log = MaintenanceLog(
        user_id     = user.id,
        part_id     = part_id,
        part_name   = part_name,
        km_odometro = km_odometro,
        km_rodado   = km_rodado,
        custo       = custo,
        note        = note,
        date        = log_date,
    )
    db.session.add(log)
    db.session.commit()
    return jsonify(log.to_dict()), 201


# ─────────────────────────────────────────────────────────────────────────────
# DELETE /api/maintenance/<id>
# ─────────────────────────────────────────────────────────────────────────────

@maintenance_bp.route('/<int:log_id>', methods=['DELETE'])
@jwt_required
def delete_maintenance(log_id):
    user = current_user()
    log  = MaintenanceLog.query.filter_by(id=log_id, user_id=user.id).first()
    if not log:
        return jsonify({'error': 'Registro não encontrado'}), 404
    db.session.delete(log)
    db.session.commit()
    return jsonify({'ok': True})
