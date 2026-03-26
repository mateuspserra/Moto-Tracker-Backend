from flask import Blueprint, request, jsonify
from models import db, Goal
from auth import jwt_required, current_user
from schemas import safe_float

goals_bp = Blueprint('goals', __name__)


@goals_bp.route('', methods=['GET'])
@jwt_required
def get_goals():
    user = current_user()
    goal = Goal.query.filter_by(user_id=user.id).first()
    if not goal:
        goal = Goal(user_id=user.id)
        db.session.add(goal)
        db.session.commit()
    return jsonify(goal.to_dict())


@goals_bp.route('', methods=['PUT'])
@jwt_required
def update_goals():
    user = current_user()
    data = request.get_json() or {}

    try:
        meta_dia    = safe_float(data.get('meta_dia'),    label='meta_dia')
        meta_semana = safe_float(data.get('meta_semana'), label='meta_semana')
    except ValueError as e:
        return jsonify({'error': str(e)}), 400

    goal = Goal.query.filter_by(user_id=user.id).first()
    if not goal:
        goal = Goal(user_id=user.id)
        db.session.add(goal)

    if 'meta_dia'    in data: goal.meta_dia    = meta_dia
    if 'meta_semana' in data: goal.meta_semana = meta_semana
    db.session.commit()
    return jsonify(goal.to_dict())
