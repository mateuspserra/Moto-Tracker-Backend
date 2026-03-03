from flask import Blueprint, request, jsonify, current_app
from models import db, Goal

goals_bp = Blueprint('goals', __name__)


@goals_bp.route('', methods=['GET'])
def get_goals():
    jwt_required = current_app.jwt_required

    @jwt_required
    def _inner():
        user = current_app.current_user()
        goal = Goal.query.filter_by(user_id=user.id).first()
        if not goal:
            goal = Goal(user_id=user.id)
            db.session.add(goal)
            db.session.commit()
        return jsonify(goal.to_dict())

    return _inner()


@goals_bp.route('', methods=['PUT'])
def update_goals():
    jwt_required = current_app.jwt_required

    @jwt_required
    def _inner():
        user = current_app.current_user()
        data = request.get_json() or {}
        goal = Goal.query.filter_by(user_id=user.id).first()
        if not goal:
            goal = Goal(user_id=user.id)
            db.session.add(goal)
        if 'meta_dia'    in data: goal.meta_dia    = float(data['meta_dia'])
        if 'meta_semana' in data: goal.meta_semana = float(data['meta_semana'])
        db.session.commit()
        return jsonify(goal.to_dict())

    return _inner()
