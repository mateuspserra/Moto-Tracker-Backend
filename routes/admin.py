"""
routes/admin.py — Super Admin API (versão unificada definitiva)
Todas as rotas exigem is_admin=True no JWT via @jwt_required.

Features:
  - stats, growth, users, subscriptions, ban, delete, impersonate gated by env
  - push notifications (Expo)
  - maintenance mode & app config
  - admin activity logs
  - device trials
  - deploy & build via GitHub Actions
  - export CSV (streaming)
  - waitlist management
  - create DB indexes
"""

import os
import io
import csv
import json
import re
import urllib.request
from datetime import datetime, timezone, date, timedelta
from flask import Blueprint, jsonify, request, current_app, Response, stream_with_context
from models import (
    AdminLog,
    AppConfig,
    Coupon,
    DeviceTrial,
    EmailCampaign,
    Entry,
    Gasto,
    Goal,
    MaintenanceLog,
    Subscription,
    SupportTicket,
    TicketMessage,
    User,
    db,
)
from sqlalchemy.orm import selectinload
from sqlalchemy import func, text

# Importar Waitlist apenas se o modelo existir (compatibilidade)
try:
    from models import Waitlist
    _HAS_WAITLIST = True
except ImportError:
    _HAS_WAITLIST = False

from auth import current_token_payload, current_user, jwt_required, make_token
from schemas import parse_date, safe_float

admin_bp = Blueprint('admin', __name__)


# ── Helpers ────────────────────────────────────────────────────────────────────

def _require_admin():
    user = current_user()
    if not user:
        return None, (jsonify({'error': 'Usuário não encontrado'}), 404)
    if current_token_payload().get('support_session'):
        return None, (jsonify({'error': 'Sessao de suporte nao pode acessar esta rota administrativa.'}), 403)
    if not user.is_admin:
        return None, (jsonify({'error': 'Acesso negado — apenas super admins'}), 403)
    return user, None


def _get_ip():
    forwarded_for = request.headers.get('X-Forwarded-For', '').strip()
    if forwarded_for:
        return forwarded_for.split(',')[-1].strip()
    return request.remote_addr or 'unknown'


def _mask_email(value):
    raw = str(value or '').strip()
    if not raw:
        return ''
    local, sep, domain = raw.partition('@')
    if not sep:
        return raw[:2] + '***' if len(raw) > 2 else raw[:1] + '***'
    visible_local = local[:2] if len(local) > 2 else local[:1]
    return f'{visible_local}***@{domain}'


def _mask_ip(value):
    raw = str(value or '').strip()
    if not raw:
        return ''
    if '.' in raw and ':' not in raw:
        parts = raw.split('.')
        if len(parts) == 4 and all(part.isdigit() for part in parts):
            return f'{parts[0]}.{parts[1]}.x.x'
    if ':' in raw:
        parts = [part for part in raw.split(':') if part]
        if parts:
            return ':'.join(parts[:2]) + ':*'
    return 'masked'


def _mask_emails_in_text(value):
    raw = str(value or '')
    return re.sub(
        r'([A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,})',
        lambda match: _mask_email(match.group(1)),
        raw,
        flags=re.IGNORECASE,
    )


def _log(admin, action, target_id=None, detail=''):
    try:
        entry = AdminLog(
            admin_id  = admin.id,
            action    = action,
            target_id = target_id,
            detail    = _mask_emails_in_text(detail),
            ip        = _mask_ip(_get_ip()),
        )
        db.session.add(entry)
        db.session.commit()
    except Exception as e:
        current_app.logger.error(f'[ADMINLOG] Erro ao salvar log: {e}')


def _get_config(key, default=''):
    try:
        row = db.session.get(AppConfig, key)
        if row:
            return row.value
    except Exception:
        pass
    return os.environ.get(key.upper(), default)


def _set_config(key, value):
    row = db.session.get(AppConfig, key)
    if row:
        row.value = str(value)
        row.updated_at = datetime.now(timezone.utc)
    else:
        row = AppConfig(key=key, value=str(value))
        db.session.add(row)
    db.session.commit()


_INTERNAL_ACCOUNTS_CONFIG_KEY = 'admin_internal_account_ids'


def _json_int_set(raw):
    try:
        values = json.loads(raw or '[]')
    except Exception:
        values = []
    result = set()
    for value in values if isinstance(values, list) else []:
        try:
            result.add(int(value))
        except Exception:
            continue
    return result


def _csv_int_set(raw):
    result = set()
    for value in str(raw or '').split(','):
        value = value.strip()
        if not value:
            continue
        try:
            result.add(int(value))
        except Exception:
            continue
    return result


def _stored_internal_account_ids():
    row = db.session.get(AppConfig, _INTERNAL_ACCOUNTS_CONFIG_KEY)
    return _json_int_set(row.value if row else '[]')


def _internal_account_ids():
    ids = _stored_internal_account_ids()
    ids.update(_csv_int_set(os.environ.get('ADMIN_INTERNAL_USER_IDS', '')))
    ids.update(_csv_int_set(os.environ.get('ADMIN_INTERNAL_ACCOUNT_IDS', '')))
    return ids


def _internal_account_emails():
    raw = os.environ.get('ADMIN_INTERNAL_ACCOUNT_EMAILS', '')
    return {part.strip().lower() for part in raw.split(',') if part.strip()}


def _is_internal_account(user):
    if not user:
        return False
    if user.is_admin:
        return True
    if user.id in _internal_account_ids():
        return True
    return (user.email or '').strip().lower() in _internal_account_emails()


def _set_internal_account(user_id, enabled):
    ids = _stored_internal_account_ids()
    if enabled:
        ids.add(int(user_id))
    else:
        ids.discard(int(user_id))
    _set_config(_INTERNAL_ACCOUNTS_CONFIG_KEY, json.dumps(sorted(ids)))


def _support_user_summary(user):
    sub = user.subscription
    return {
        'id': user.id,
        'public_id': user.public_id,
        'email': user.email,
        'name': user.name,
        'is_admin': bool(user.is_admin),
        'is_internal_account': _is_internal_account(user),
        'created_at': user.created_at.isoformat() if user.created_at else None,
        'subscription': {
            'plan': sub.plan if sub else 'free',
            'status': sub.status if sub else 'free',
            'expires_at': sub.expiry_date.isoformat() if sub and sub.expiry_date else None,
        },
    }


def _require_support_session(write=False):
    admin = current_user()
    if not admin:
        return None, None, None, (jsonify({'error': 'Administrador nao encontrado'}), 404)
    if not admin.is_admin:
        return None, None, None, (jsonify({'error': 'Acesso administrativo ausente.'}), 403)

    payload = current_token_payload()
    if not payload.get('support_session'):
        return None, None, None, (jsonify({'error': 'Sessao de suporte ausente.'}), 403)

    try:
        target_id = int(payload.get('support_target_user_id') or 0)
    except Exception:
        target_id = 0
    target = db.session.get(User, target_id)
    if not target:
        return None, None, None, (jsonify({'error': 'Usuario alvo nao encontrado'}), 404)

    if write and not bool(payload.get('support_write')):
        return None, None, None, (jsonify({'error': 'Sessao de suporte somente leitura.'}), 403)

    return admin, target, payload, None


def _safe_metric(label, default, fn):
    try:
        return fn()
    except Exception as exc:
        db.session.rollback()
        current_app.logger.exception(
            f'[admin.stats] falha ao calcular {label}: {exc}'
        )
        return default


def _safe_int(value, default):
    try:
        return int(str(value).strip())
    except Exception:
        return default


def _safe_float(value, default):
    try:
        return float(str(value).strip())
    except Exception:
        return default


def _date_bucket_key(value):
    if value is None:
        return None
    if isinstance(value, str):
        return value[:10]
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    try:
        return value.isoformat()[:10]
    except Exception:
        return str(value)[:10]


def _get_github_actions_token():
    for key in ('GITHUB_ACTIONS_TOKEN', 'GITHUB_TOKEN', 'GITHUB_PAT'):
        value = str(os.environ.get(key, '') or '').strip()
        if value:
            return value, key
    return '', ''


def _get_github_actions_env_presence():
    return {
        key: bool(str(os.environ.get(key, '') or '').strip())
        for key in ('GITHUB_ACTIONS_TOKEN', 'GITHUB_TOKEN', 'GITHUB_PAT')
    }


def _github_actions_config_error():
    presence = _get_github_actions_env_presence()
    current_app.logger.error(
        '[ADMIN] Nenhum token GitHub configurado. envs=%s repo=%s preview_workflow=%s production_workflow=%s',
        presence,
        os.environ.get('GITHUB_REPO', 'mateuspserra/Moto-Tracker-Frontend-APK'),
        os.environ.get('GITHUB_PREVIEW_WORKFLOW', 'eas-preview.yml'),
        os.environ.get('GITHUB_PRODUCTION_WORKFLOW', 'eas-production.yml'),
    )
    return jsonify({
        'error': 'Nenhum token GitHub configurado no backend. Configure GITHUB_ACTIONS_TOKEN, GITHUB_TOKEN ou GITHUB_PAT.',
        'checked_envs': presence,
    }), 500


def _github_repo():
    default_repo = 'mateuspserra/Moto-Tracker-Frontend-APK'
    repo = str(os.environ.get('GITHUB_REPO', default_repo) or '').strip()
    return repo or default_repo


def _normalize_release_workflow(channel, workflow_name):
    name = str(channel or 'production').strip().lower()
    raw = str(workflow_name or '').strip()
    fallback = 'eas-preview.yml' if name == 'preview' else 'eas-production.yml'
    lowered = raw.lower()

    if lowered in ('eas-build.yml', 'eas-update.yml'):
        current_app.logger.warning(
            '[ADMIN] Workflow legado detectado para %s: %s -> %s',
            name,
            raw,
            fallback,
        )
        return fallback

    return raw or fallback


def _release_target(channel):
    name = str(channel or 'production').strip().lower()
    if name not in ('preview', 'production'):
        name = 'production'

    if name == 'preview':
        workflow = _normalize_release_workflow(
            'preview',
            os.environ.get('GITHUB_PREVIEW_WORKFLOW', 'eas-preview.yml') or ''
        )
        return {
            'channel': 'preview',
            'git_ref': 'preview',
            'workflow': workflow,
        }

    workflow = _normalize_release_workflow(
        'production',
        os.environ.get('GITHUB_PRODUCTION_WORKFLOW', 'eas-production.yml') or ''
    )
    return {
        'channel': 'production',
        'git_ref': 'main',
        'workflow': workflow,
    }


def _workflow_channel_from_name(workflow_name):
    raw = str(workflow_name or '').strip().lower()
    if 'preview' in raw:
        return 'preview'
    return 'production'


def _workflow_action_from_run(run):
    title = str(run.get('display_title') or '').strip().lower()
    if 'build' in title:
        return 'build'
    if 'update' in title or 'ota' in title:
        return 'update'
    return ''


def _expected_android_upload_sha1():
    return str(
        os.environ.get(
            'EXPECTED_ANDROID_UPLOAD_SHA1',
            '34:DD:84:FE:CE:56:E4:A4:42:F9:9B:D1:A7:FE:9C:96:7A:69:99:A9',
        ) or ''
    ).strip()


def _expected_android_upload_sha256():
    return str(os.environ.get('EXPECTED_ANDROID_UPLOAD_SHA256', '') or '').strip()


def _admin_feature_flags():
    impersonation_enabled = str(
        os.environ.get('ADMIN_ENABLE_IMPERSONATION', '')
    ).strip().lower() in ('1', 'true', 'yes', 'on')
    return {
        'play_store_only': True,
        'ota_enabled': False,
        'impersonation_enabled': impersonation_enabled,
    }


def _admin_ops_check_database():
    try:
        db.session.execute(text('SELECT 1'))
        return {'status': 'ok', 'message': 'Banco respondendo'}
    except Exception as exc:
        db.session.rollback()
        current_app.logger.warning('[admin.ops] banco indisponivel: %s', exc)
        return {'status': 'error', 'message': 'Banco indisponivel'}


def _admin_ops_check_redis():
    try:
        import redis
        broker_url = os.environ.get('REDIS_URL', 'redis://localhost:6379/0')
        client = redis.from_url(broker_url, socket_timeout=1)
        client.ping()
        return {'status': 'ok', 'message': 'Redis respondendo'}
    except Exception as exc:
        current_app.logger.warning('[admin.ops] redis indisponivel: %s', exc)
        return {'status': 'degraded', 'message': 'Redis indisponivel ou nao configurado'}


def _latest_production_build_summary():
    github_token, _ = _get_github_actions_token()
    if not github_token:
        return {'status': 'unknown', 'message': 'Token GitHub ausente'}

    try:
        runs = _fetch_workflow_runs(
            _github_repo(),
            github_token,
            [_release_target('production')['workflow']],
            per_page=5,
        )
        build_runs = [
            run for run in runs
            if _workflow_action_from_run(run) == 'build'
        ]
        latest = build_runs[0] if build_runs else None
        if not latest:
            return {'status': 'unknown', 'message': 'Nenhum build AAB encontrado'}

        return {
            'id': str(latest.get('id') or ''),
            'status': latest.get('status') or 'unknown',
            'conclusion': latest.get('conclusion'),
            'created_at': latest.get('created_at'),
            'updated_at': latest.get('updated_at'),
            'url': latest.get('html_url'),
            'workflow': latest.get('_workflow'),
        }
    except Exception as exc:
        current_app.logger.warning('[admin.ops] falha ao buscar workflow: %s', exc)
        return {'status': 'unknown', 'message': 'Nao foi possivel consultar GitHub Actions'}


def _configured_check(configured, ok_message, missing_message, degraded=False):
    if configured:
        return {'status': 'ok', 'message': ok_message}
    return {'status': 'degraded' if degraded else 'error', 'message': missing_message}


def _auth_secret_check():
    insecure_fragments = ('dev-only', 'troque-esta-chave', 'not-for-production')
    missing = []
    insecure = []
    for key in ('SECRET_KEY', 'JWT_SECRET_KEY'):
        value = str(os.environ.get(key) or '').strip()
        if not value:
            missing.append(key)
            continue
        if len(value) < 32 or any(fragment in value for fragment in insecure_fragments):
            insecure.append(key)

    if missing:
        return {'status': 'error', 'message': f'Segredo(s) ausente(s): {", ".join(missing)}'}
    if insecure:
        return {'status': 'error', 'message': f'Segredo(s) inseguro(s): {", ".join(insecure)}'}
    return {'status': 'ok', 'message': 'SECRET_KEY e JWT_SECRET_KEY configurados com tamanho minimo'}


def _github_api_request(url, github_token, method='GET', payload=None, timeout=15, max_redirects=1):
    data = None
    if payload is not None:
        if isinstance(payload, bytes):
            data = payload
        else:
            data = json.dumps(payload).encode()

    headers = {
        'Authorization': f'Bearer {github_token}',
        'Accept': 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2022-11-28',
    }
    if data is not None:
        headers['Content-Type'] = 'application/json'

    current_url = url
    remaining_redirects = max_redirects

    while True:
        req = urllib.request.Request(
            current_url,
            data=data,
            headers=headers,
            method=method,
        )

        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as exc:
            if exc.code not in (301, 302, 307, 308) or remaining_redirects <= 0:
                raise

            body = exc.read().decode(errors='ignore')
            redirect_url = str(exc.headers.get('Location') or '').strip()

            if not redirect_url and body:
                try:
                    redirect_url = str(json.loads(body).get('url') or '').strip()
                except Exception:
                    redirect_url = ''

            if not redirect_url:
                raise

            current_app.logger.warning(
                '[ADMIN] GitHub redirect detectado: %s -> %s',
                current_url,
                redirect_url,
            )
            current_url = redirect_url
            remaining_redirects -= 1


def _fetch_workflow_runs(github_repo, github_token, workflows, per_page=5):
    runs = []

    for workflow in workflows:
        try:
            with _github_api_request(
                f'https://api.github.com/repos/{github_repo}/actions/workflows/{workflow}/runs?per_page={per_page}',
                github_token,
                method='GET',
            ) as resp:
                result = json.loads(resp.read())

            for run in result.get('workflow_runs', []):
                item = dict(run)
                item['_workflow'] = workflow
                runs.append(item)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                current_app.logger.warning(
                    '[ADMIN] Workflow nao encontrado no GitHub: repo=%s workflow=%s',
                    github_repo,
                    workflow,
                )
                continue
            raise

    runs.sort(key=lambda run: str(run.get('created_at') or ''), reverse=True)
    return runs


_SEMVER_RE = re.compile(r'^\s*(\d+)\.(\d+)\.(\d+)\s*$')


def _normalize_semver(value, default='1.0.0'):
    raw = str(value or '').strip()
    match = _SEMVER_RE.match(raw)
    if match:
        major, minor, patch = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
        return f'{major}.{minor}.{patch}'

    fallback = str(default or '1.0.0').strip()
    fallback_match = _SEMVER_RE.match(fallback)
    if fallback_match:
        major, minor, patch = (
            int(fallback_match.group(1)),
            int(fallback_match.group(2)),
            int(fallback_match.group(3)),
        )
        return f'{major}.{minor}.{patch}'
    return '1.0.0'


def _bump_semver(version, bump_kind):
    major, minor, patch = [int(x) for x in str(version).split('.')]
    if bump_kind == 'major':
        return f'{major + 1}.0.0'
    if bump_kind == 'minor':
        return f'{major}.{minor + 1}.0'
    return f'{major}.{minor}.{patch + 1}'


# ── Dashboard stats ────────────────────────────────────────────────────────────

@admin_bp.route('/api/admin/stats')
@jwt_required
def admin_stats():
    _, err = _require_admin()
    if err: return err

    total_users   = User.query.count()
    pro_users     = _safe_metric(
        'pro_users',
        0,
        lambda: Subscription.query.filter(
            Subscription.plan == 'pro',
            Subscription.status.in_(['active', 'trial', 'lifetime'])
        ).count(),
    )
    free_users    = max(total_users - pro_users, 0)
    trial_users   = _safe_metric(
        'trial_users', 0, lambda: Subscription.query.filter_by(status='trial').count()
    )
    expired_users = _safe_metric(
        'expired_users', 0, lambda: Subscription.query.filter_by(status='expired').count()
    )
    banned_users  = _safe_metric(
        'banned_users', 0, lambda: Subscription.query.filter_by(status='banned').count()
    )
    support_open_tickets = _safe_metric(
        'support_open_tickets', 0, lambda: SupportTicket.query.filter_by(status='open').count()
    )
    support_replied_tickets = _safe_metric(
        'support_replied_tickets',
        0,
        lambda: SupportTicket.query.filter_by(status='replied').count(),
    )
    support_active_tickets = support_open_tickets + support_replied_tickets

    week_ago    = datetime.now(timezone.utc) - timedelta(days=7)
    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    new_week  = _safe_metric(
        'new_week', 0, lambda: User.query.filter(User.created_at >= week_ago).count()
    )
    new_today = _safe_metric(
        'new_today', 0, lambda: User.query.filter(User.created_at >= today_start).count()
    )

    plan_price  = _safe_float(os.environ.get('PLAN_PRICE', '12.90'), 12.90)
    active_paid = _safe_metric(
        'active_paid', 0, lambda: Subscription.query.filter_by(plan='pro', status='active').count()
    )
    mrr         = round(active_paid * plan_price, 2)
    push_count  = _safe_metric(
        'push_count',
        0,
        lambda: User.query.filter(User.push_token != None, User.push_token != '').count(),
    )
    online_window_seconds = max(
        60,
        min(
            _safe_int(
                _get_config(
                    'online_window_seconds',
                    os.environ.get('ONLINE_WINDOW_SECONDS', '300'),
                ),
                300,
            ),
            3600,
        ),
    )
    now_ts = int(datetime.now(timezone.utc).timestamp())
    online_cutoff = now_ts - online_window_seconds
    cleanup_window_seconds = max(
        _safe_int(os.environ.get('PRESENCE_CLEANUP_SECONDS', '604800'), 604800),
        3600,
    )
    cleanup_cutoff = now_ts - cleanup_window_seconds
    online_users = 0
    try:
        presence_rows = AppConfig.query.filter(AppConfig.key.like('presence_user_%')).all()
        online_ids = set()
        stale_presence_keys = []
        for row in presence_rows:
            try:
                uid = int(str(row.key).split('presence_user_', 1)[1])
                ts = int(float(row.value or 0))
                if ts >= online_cutoff:
                    online_ids.add(uid)
                if ts < cleanup_cutoff:
                    stale_presence_keys.append(row.key)
            except Exception:
                continue
        if stale_presence_keys:
            AppConfig.query.filter(AppConfig.key.in_(stale_presence_keys)).delete(synchronize_session=False)
            db.session.commit()
        online_users = min(len(online_ids), total_users)
    except Exception:
        online_users = 0
    offline_users = max(total_users - online_users, 0)

    waitlist_total = 0
    if _HAS_WAITLIST:
        try:
            waitlist_total = Waitlist.query.count()
        except Exception:
            pass

    conversion_rate = 0
    if (active_paid + trial_users) > 0:
        conversion_rate = round((active_paid / (active_paid + trial_users)) * 100, 1)

    churn_rate = 0
    if (active_paid + expired_users) > 0:
        churn_rate = round((expired_users / (active_paid + expired_users)) * 100, 1)

    try:
        import redis
        broker_url = os.environ.get('REDIS_URL', 'redis://localhost:6379/0')
        r = redis.from_url(broker_url, socket_timeout=1)
        r.ping()
        redis_status = 'online'
    except Exception:
        redis_status = 'offline'

    return jsonify({
        'total_users':     total_users,
        'pro_users':       pro_users,
        'free_users':      free_users,
        'trial_users':     trial_users,
        'expired_users':   expired_users,
        'banned_users':    banned_users,
        'new_today':       new_today,
        'new_week':        new_week,
        'mrr':             mrr,
        'plan_price':      plan_price,
        'push_tokens':     push_count,
        'online_users':    online_users,
        'offline_users':   offline_users,
        'online_window_seconds': online_window_seconds,
        'waitlist_total':  waitlist_total,
        'support_active_tickets': support_active_tickets,
        'support_open_tickets': support_open_tickets,
        'support_replied_tickets': support_replied_tickets,
        'conversion_rate': conversion_rate,
        'churn_rate':      churn_rate,
        'redis_status':    redis_status,
        'funnel': {
            'registered': total_users,
            'trial':      trial_users,
            'pro':        active_paid,
        }
    })


@admin_bp.route('/api/admin/ops-summary')
@jwt_required
def admin_ops_summary():
    _, err = _require_admin()
    if err: return err

    now = datetime.now(timezone.utc)
    day_ago = now - timedelta(days=1)
    week_ago = now - timedelta(days=7)

    db_check = _admin_ops_check_database()
    redis_check = _admin_ops_check_redis()
    flags = _admin_feature_flags()

    total_users = _safe_metric('ops_total_users', 0, lambda: User.query.count())
    push_tokens = _safe_metric(
        'ops_push_tokens',
        0,
        lambda: User.query.filter(User.push_token != None, User.push_token != '').count(),
    )
    new_24h = _safe_metric(
        'ops_new_24h',
        0,
        lambda: User.query.filter(User.created_at >= day_ago).count(),
    )
    trial_users = _safe_metric(
        'ops_trial_users',
        0,
        lambda: Subscription.query.filter_by(status='trial').count(),
    )
    active_paid = _safe_metric(
        'ops_active_paid',
        0,
        lambda: Subscription.query.filter_by(plan='pro', status='active').count(),
    )
    expired_users = _safe_metric(
        'ops_expired_users',
        0,
        lambda: Subscription.query.filter_by(status='expired').count(),
    )
    lifetime_users = _safe_metric(
        'ops_lifetime_users',
        0,
        lambda: Subscription.query.filter_by(status='lifetime').count(),
    )
    google_play_users = _safe_metric(
        'ops_google_play_users',
        0,
        lambda: Subscription.query.filter(Subscription.billing_provider == 'google_play').count(),
    )
    subscriptionless_users = _safe_metric(
        'ops_subscriptionless_users',
        0,
        lambda: User.query.outerjoin(Subscription).filter(Subscription.id == None).count(),
    )
    support_open = _safe_metric(
        'ops_support_open',
        0,
        lambda: SupportTicket.query.filter_by(status='open').count(),
    )
    support_replied = _safe_metric(
        'ops_support_replied',
        0,
        lambda: SupportTicket.query.filter_by(status='replied').count(),
    )
    support_stale = _safe_metric(
        'ops_support_stale',
        0,
        lambda: SupportTicket.query.filter(
            SupportTicket.status.in_(['open', 'replied']),
            SupportTicket.updated_at < day_ago,
        ).count(),
    )
    recent_500_logs = _safe_metric(
        'ops_recent_500_logs',
        0,
        lambda: AdminLog.query.filter(
            AdminLog.created_at >= day_ago,
            AdminLog.detail.ilike('%500%'),
        ).count(),
    )
    destructive_logs_7d = _safe_metric(
        'ops_destructive_logs_7d',
        0,
        lambda: AdminLog.query.filter(
            AdminLog.created_at >= week_ago,
            AdminLog.action.in_(['delete', 'ban', 'unban', 'revoke', 'reset_password']),
        ).count(),
    )

    latest_logs = _safe_metric(
        'ops_latest_logs',
        [],
        lambda: [
            row.to_dict()
            for row in AdminLog.query.order_by(AdminLog.created_at.desc()).limit(5).all()
        ],
    )

    github_token, _ = _get_github_actions_token()
    github_config = {
        'configured': bool(github_token),
        'repo': _github_repo(),
        'production_workflow': _release_target('production')['workflow'],
    }
    auth_check = _auth_secret_check()
    google_play_credentials_configured = bool(
        os.environ.get('GOOGLE_PLAY_SERVICE_ACCOUNT_JSON')
        or os.environ.get('GOOGLE_PLAY_SERVICE_ACCOUNT_FILE')
    )
    google_play_skus_configured = bool(os.environ.get('GOOGLE_PLAY_SUBSCRIPTION_SKUS'))
    google_play_check = _configured_check(
        bool(os.environ.get('GOOGLE_PLAY_PACKAGE_NAME'))
        and google_play_credentials_configured
        and google_play_skus_configured,
        'Google Play configurado',
        'GOOGLE_PLAY_PACKAGE_NAME, credencial ou SKUs ausentes',
        degraded=True,
    )
    email_check = _configured_check(
        bool(os.environ.get('RESEND_API_KEY') or os.environ.get('BREVO_API_KEY') or os.environ.get('BRAVE_API_KEY')),
        'Email transacional configurado',
        'Provider de email sem chave API',
        degraded=True,
    )

    release = {
        'mode': 'play_store_aab',
        'ota_enabled': False,
        'app_version': _normalize_semver(
            _get_config('app_version', os.environ.get('APP_VERSION', '1.0.1')),
            '1.0.1',
        ),
        'android_version_code': _safe_int(_get_config('android_version_code', os.environ.get('APP_ANDROID_VERSION_CODE', '5')), 5),
        'next_android_version_code': _safe_int(_get_config('android_version_code', os.environ.get('APP_ANDROID_VERSION_CODE', '5')), 5) + 1,
        'expected_android_upload_sha1': _expected_android_upload_sha1(),
        'expected_android_upload_sha256': _expected_android_upload_sha256(),
        'latest_build': _latest_production_build_summary(),
    }

    alerts = []
    if db_check['status'] != 'ok':
        alerts.append({'severity': 'critical', 'title': 'Banco indisponivel', 'detail': db_check['message']})
    if redis_check['status'] != 'ok':
        alerts.append({'severity': 'high', 'title': 'Redis/Celery degradado', 'detail': redis_check['message']})
    if not github_config['configured']:
        alerts.append({'severity': 'high', 'title': 'GitHub Actions sem token', 'detail': 'Build AAB pelo painel nao pode ser disparado.'})
    if auth_check['status'] != 'ok':
        alerts.append({'severity': 'critical', 'title': 'Segredos de autenticacao incompletos', 'detail': auth_check['message']})
    if google_play_check['status'] != 'ok':
        alerts.append({'severity': 'medium', 'title': 'Google Play degradado', 'detail': google_play_check['message']})
    if push_tokens <= 0:
        alerts.append({'severity': 'medium', 'title': 'Push sem audiencia', 'detail': 'Nenhum usuario com push token ativo.'})
    if subscriptionless_users > 0:
        alerts.append({'severity': 'high', 'title': 'Usuarios sem assinatura', 'detail': f'{subscriptionless_users} usuario(s) sem registro em subscriptions.'})
    if support_open > 0:
        alerts.append({'severity': 'medium', 'title': 'Chamados abertos', 'detail': f'{support_open} chamado(s) aguardando resposta.'})
    if support_stale > 0:
        alerts.append({'severity': 'medium', 'title': 'Suporte parado ha mais de 24h', 'detail': f'{support_stale} chamado(s) ativo(s) sem atualizacao recente.'})
    if recent_500_logs > 0:
        alerts.append({'severity': 'medium', 'title': 'Erros 500 recentes', 'detail': f'{recent_500_logs} ocorrencia(s) nos logs administrativos.'})
    if flags['impersonation_enabled']:
        alerts.append({'severity': 'medium', 'title': 'Impersonacao habilitada', 'detail': 'Desabilite ADMIN_ENABLE_IMPERSONATION apos diagnostico.'})

    return jsonify({
        'ok': db_check['status'] == 'ok',
        'generated_at': now.isoformat(),
        'checks': {
            'database': db_check,
            'redis': redis_check,
            'auth': auth_check,
            'google_play': google_play_check,
            'email': email_check,
            'push': {
                'status': 'ok' if push_tokens > 0 else 'degraded',
                'message': f'{push_tokens} push token(s) ativo(s)' if push_tokens > 0 else 'Sem push tokens ativos',
            },
            'github_actions': {
                'status': 'ok' if github_config['configured'] else 'error',
                'message': 'Token configurado' if github_config['configured'] else 'Token ausente',
            },
        },
        'release': release,
        'users': {
            'total': total_users,
            'new_24h': new_24h,
            'without_subscription': subscriptionless_users,
        },
        'subscriptions': {
            'active_paid': active_paid,
            'trial': trial_users,
            'expired': expired_users,
            'lifetime': lifetime_users,
            'google_play': google_play_users,
        },
        'support': {
            'open': support_open,
            'replied': support_replied,
            'active': support_open + support_replied,
            'stale_24h': support_stale,
        },
        'security': {
            **flags,
            'destructive_actions_7d': destructive_logs_7d,
        },
        'github': github_config,
        'recent_admin_logs': latest_logs,
        'alerts': alerts,
    })


# ── Crescimento ────────────────────────────────────────────────────────────────

@admin_bp.route('/api/admin/growth')
@jwt_required
def admin_growth():
    _, err = _require_admin()
    if err: return err

    days = min(max(_safe_int(request.args.get('days', 30), 30), 1), 365)
    start_day = date.today() - timedelta(days=days - 1)
    start_dt = datetime(start_day.year, start_day.month, start_day.day)
    counts_by_day = {}

    try:
        rows = (
            db.session.query(
                func.date(User.created_at).label('created_day'),
                func.count(User.id).label('total'),
            )
            .filter(User.created_at.isnot(None))
            .filter(User.created_at >= start_dt)
            .group_by(func.date(User.created_at))
            .all()
        )
        for row in rows:
            bucket = _date_bucket_key(row.created_day)
            if bucket:
                counts_by_day[bucket] = int(row.total or 0)
    except Exception as exc:
        db.session.rollback()
        current_app.logger.exception(
            f'[admin.growth] falha ao calcular crescimento: {exc}'
        )

    result = []
    for i in range(days - 1, -1, -1):
        d = date.today() - timedelta(days=i)
        result.append({'date': d.isoformat(), 'count': counts_by_day.get(d.isoformat(), 0)})
    return jsonify(result)


# ── Usuários ───────────────────────────────────────────────────────────────────

@admin_bp.route('/api/admin/users')
@jwt_required
def admin_list_users():
    _, err = _require_admin()
    if err: return err

    page     = max(_safe_int(request.args.get('page', 1), 1), 1)
    per_page = min(max(_safe_int(request.args.get('per_page', 25), 25), 1), 100)
    search   = request.args.get('search', '').strip()
    status_f = request.args.get('status', '')
    plan_f   = request.args.get('plan', '')
    admin_f  = request.args.get('admin', '').strip().lower()

    query = User.query.options(selectinload(User.subscription)).outerjoin(Subscription)
    if search:
        search_filters = [
            User.email.ilike(f'%{search}%'),
            User.name.ilike(f'%{search}%'),
        ]
        normalized_public_id = search.upper()
        if normalized_public_id.startswith('MT-'):
            public_id_number = normalized_public_id.replace('MT-', '', 1).strip()
            if public_id_number.isdigit():
                search_filters.append(User.id == int(public_id_number))
        elif search.isdigit():
            search_filters.append(User.id == int(search))
        query = query.filter(db.or_(*search_filters))
    if status_f:
        query = query.filter(Subscription.status == status_f)
    if plan_f:
        query = query.filter(Subscription.plan == plan_f)
    if admin_f in ('1', 'true', 'yes', 'admin'):
        query = query.filter(User.is_admin == True)
    elif admin_f in ('0', 'false', 'no', 'user'):
        query = query.filter(User.is_admin == False)

    query = query.order_by(User.created_at.desc())
    total = query.count()
    users = query.offset((page - 1) * per_page).limit(per_page).all()
    user_ids = [u.id for u in users]
    ticket_counts = {}
    admin_action_counts = {}
    if user_ids:
        ticket_counts = dict(
            db.session.query(SupportTicket.user_id, func.count(SupportTicket.id))
            .filter(SupportTicket.user_id.in_(user_ids))
            .group_by(SupportTicket.user_id)
            .all()
        )
        admin_action_counts = dict(
            db.session.query(AdminLog.target_id, func.count(AdminLog.id))
            .filter(AdminLog.target_id.in_(user_ids))
            .group_by(AdminLog.target_id)
            .all()
        )

    result = []
    for u in users:
        sub = u.subscription
        result.append({
            'id': u.id, 'public_id': u.public_id, 'email': u.email,
            'name': u.name, 'is_admin': u.is_admin, 'push_token': bool(u.push_token),
            'is_internal_account': _is_internal_account(u),
            'created_at': u.created_at.isoformat() if u.created_at else None,
            'tickets_count': int(ticket_counts.get(u.id, 0) or 0),
            'admin_actions_count': int(admin_action_counts.get(u.id, 0) or 0),
            'subscription': {
                'plan':       sub.plan       if sub else 'free',
                'status':     sub.status     if sub else 'free',
                'expires_at': sub.expiry_date.isoformat() if sub and sub.expiry_date else None,
            }
        })

    return jsonify({'users': result, 'total': total, 'page': page,
                    'pages': max(1, (total + per_page - 1) // per_page)})


@admin_bp.route('/api/admin/users/<int:uid>')
@jwt_required
def admin_user_detail(uid):
    _, err = _require_admin()
    if err: return err

    u = db.session.get(User, uid)
    if not u: return jsonify({'error': 'Usuário não encontrado'}), 404

    sub = u.subscription
    latest_ticket = (
        SupportTicket.query.filter_by(user_id=uid)
        .order_by(SupportTicket.updated_at.desc())
        .first()
    )
    latest_admin_action = (
        AdminLog.query.filter_by(target_id=uid)
        .order_by(AdminLog.created_at.desc())
        .first()
    )
    return jsonify({
        'id': u.id, 'public_id': u.public_id, 'email': u.email,
        'name': u.name, 'is_admin': u.is_admin, 'push_token': bool(u.push_token),
        'is_internal_account': _is_internal_account(u),
        'created_at': u.created_at.isoformat() if u.created_at else None,
        'subscription': {
            'plan':     sub.plan     if sub else 'free',
            'status':   sub.status   if sub else 'free',
            'expires_at': sub.expiry_date.isoformat() if sub and sub.expiry_date else None,
        },
        'stats': {
            'entries': Entry.query.filter_by(user_id=uid).count(),
            'gastos':  Gasto.query.filter_by(user_id=uid).count(),
            'tickets': SupportTicket.query.filter_by(user_id=uid).count(),
            'admin_actions': AdminLog.query.filter_by(target_id=uid).count(),
        },
        'latest_ticket': latest_ticket.to_dict() if latest_ticket else None,
        'latest_admin_action': latest_admin_action.to_dict() if latest_admin_action else None,
    })


# ---- Espelho seguro do app / suporte ----

@admin_bp.route('/api/admin/users/<int:uid>/internal-account', methods=['POST'])
@jwt_required
def admin_set_internal_account(uid):
    admin, err = _require_admin()
    if err:
        return err

    target = db.session.get(User, uid)
    if not target:
        return jsonify({'error': 'Usuario nao encontrado'}), 404

    enabled = bool((request.get_json(silent=True) or {}).get('internal'))
    _set_internal_account(uid, enabled)
    _log(
        admin,
        'internal_account_enable' if enabled else 'internal_account_disable',
        target_id=uid,
        detail=f'Conta interna {"ativada" if enabled else "desativada"} para {target.email}',
    )
    return jsonify({
        'ok': True,
        'user': _support_user_summary(target),
        'is_internal_account': _is_internal_account(target),
    })


@admin_bp.route('/api/admin/support-sessions', methods=['POST'])
@jwt_required
def admin_create_support_session():
    admin, err = _require_admin()
    if err:
        return err

    data = request.get_json(silent=True) or {}
    try:
        target_id = int(data.get('user_id') or 0)
    except Exception:
        target_id = 0
    reason = str(data.get('reason') or '').strip()
    ticket_id = str(data.get('ticket_id') or '').strip()

    if target_id < 1:
        return jsonify({'error': 'Usuario alvo invalido'}), 400
    if len(reason) < 4:
        return jsonify({'error': 'Informe um motivo para abrir o espelho do app.'}), 400

    target = db.session.get(User, target_id)
    if not target:
        return jsonify({'error': 'Usuario nao encontrado'}), 404

    is_internal = _is_internal_account(target)
    expires_in = timedelta(minutes=15)
    expires_at = datetime.now(timezone.utc) + expires_in
    token = make_token(
        admin.id,
        is_admin=True,
        expires_in=expires_in,
        extra_claims={
            'support_session': True,
            'support_target_user_id': target.id,
            'support_mode': 'internal' if is_internal else 'support',
            'support_write': bool(is_internal),
            'support_reason': reason[:120],
            'support_ticket_id': ticket_id[:40],
        },
    )
    _log(
        admin,
        'support_session_open',
        target_id=target.id,
        detail=f'Modo {"internal" if is_internal else "support"} para {target.email}; motivo={reason[:120]}',
    )
    return jsonify({
        'ok': True,
        'token': token,
        'expires_at': expires_at.isoformat(),
        'expires_in_seconds': int(expires_in.total_seconds()),
        'mode': 'internal' if is_internal else 'support',
        'read_only': not is_internal,
        'write_allowed': bool(is_internal),
        'user': _support_user_summary(target),
    })


@admin_bp.route('/api/admin/support-sessions/snapshot')
@jwt_required
def admin_support_session_snapshot():
    _, target, payload, err = _require_support_session()
    if err:
        return err

    since = date.today() - timedelta(days=30)
    entry_totals = (
        db.session.query(
            func.coalesce(func.sum(Entry.valor), 0.0),
            func.coalesce(func.sum(Entry.trip), 0.0),
            func.count(Entry.id),
        )
        .filter(Entry.user_id == target.id, Entry.date >= since)
        .one()
    )
    gasto_total = (
        db.session.query(func.coalesce(func.sum(Gasto.valor), 0.0))
        .filter(Gasto.user_id == target.id, Gasto.date >= since)
        .scalar()
    )
    gross = float(entry_totals[0] or 0)
    km = float(entry_totals[1] or 0)
    entries_count = int(entry_totals[2] or 0)
    gastos = float(gasto_total or 0)

    goal = Goal.query.filter_by(user_id=target.id).first()
    entries = (
        Entry.query
        .filter_by(user_id=target.id)
        .order_by(Entry.date.desc(), Entry.id.desc())
        .limit(12)
        .all()
    )
    abastecimentos = (
        Gasto.query
        .filter_by(user_id=target.id)
        .order_by(Gasto.date.desc(), Gasto.id.desc())
        .limit(12)
        .all()
    )
    tickets = (
        SupportTicket.query
        .filter_by(user_id=target.id)
        .order_by(SupportTicket.updated_at.desc())
        .limit(8)
        .all()
    )
    maintenance = (
        MaintenanceLog.query
        .filter_by(user_id=target.id)
        .order_by(MaintenanceLog.created_at.desc())
        .limit(8)
        .all()
    )

    return jsonify({
        'ok': True,
        'session': {
            'mode': payload.get('support_mode') or 'support',
            'read_only': not bool(payload.get('support_write')),
            'write_allowed': bool(payload.get('support_write')),
            'reason': payload.get('support_reason') or '',
            'ticket_id': payload.get('support_ticket_id') or '',
        },
        'user': _support_user_summary(target),
        'goal': goal.to_dict() if goal else {'meta_dia': 0.0, 'meta_semana': 0.0},
        'stats_30d': {
            'entries_count': entries_count,
            'gross': gross,
            'km': km,
            'gastos': gastos,
            'net': gross - gastos,
            'ticket_avg': (gross / entries_count) if entries_count else 0.0,
        },
        'latest_entries': [entry.to_dict() for entry in entries],
        'latest_gastos': [gasto.to_dict() for gasto in abastecimentos],
        'latest_tickets': [ticket.to_dict() for ticket in tickets],
        'latest_maintenance': [item.to_dict() for item in maintenance],
    })


@admin_bp.route('/api/admin/support-sessions/goal', methods=['PUT'])
@jwt_required
def admin_support_session_update_goal():
    admin, target, _, err = _require_support_session(write=True)
    if err:
        return err

    data = request.get_json(silent=True) or {}
    try:
        meta_dia = safe_float(data.get('meta_dia'), label='meta_dia')
        meta_semana = safe_float(data.get('meta_semana'), label='meta_semana')
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400

    goal = Goal.query.filter_by(user_id=target.id).first()
    if not goal:
        goal = Goal(user_id=target.id)
        db.session.add(goal)
    if 'meta_dia' in data:
        goal.meta_dia = meta_dia
    if 'meta_semana' in data:
        goal.meta_semana = meta_semana
    db.session.commit()
    _log(admin, 'support_goal_update', target_id=target.id, detail=f'Metas editadas no espelho para {target.email}')
    return jsonify({'ok': True, 'goal': goal.to_dict()})


@admin_bp.route('/api/admin/support-sessions/entries', methods=['POST'])
@jwt_required
def admin_support_session_create_entry():
    admin, target, _, err = _require_support_session(write=True)
    if err:
        return err

    data = request.get_json(silent=True) or {}
    try:
        entry_date = date.fromisoformat(parse_date(data.get('date'), required=True, label='date'))
        trip = safe_float(data.get('trip', 0), label='trip')
        valor = safe_float(data.get('valor', 0), label='valor')
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400

    entry = Entry(
        user_id=target.id,
        date=entry_date,
        trip=trip,
        valor=valor,
        note=str(data.get('note') or '')[:300],
    )
    db.session.add(entry)
    db.session.commit()
    _log(admin, 'support_entry_create', target_id=target.id, detail=f'Entrada criada no espelho para {target.email}')
    return jsonify({'ok': True, 'entry': entry.to_dict()}), 201


@admin_bp.route('/api/admin/support-sessions/gastos', methods=['POST'])
@jwt_required
def admin_support_session_create_gasto():
    admin, target, _, err = _require_support_session(write=True)
    if err:
        return err

    data = request.get_json(silent=True) or {}
    try:
        gasto_date = date.fromisoformat(parse_date(data.get('date'), required=True, label='date'))
        valor = safe_float(data.get('valor', 0), label='valor')
        litros = safe_float(data.get('litros', 0), label='litros')
        km = safe_float(data.get('km', 0), label='km')
    except ValueError as exc:
        return jsonify({'error': str(exc)}), 400

    gasto = Gasto(
        user_id=target.id,
        date=gasto_date,
        valor=valor,
        litros=litros,
        km_odometro=km,
    )
    db.session.add(gasto)
    db.session.commit()
    _log(admin, 'support_gasto_create', target_id=target.id, detail=f'Gasto criado no espelho para {target.email}')
    return jsonify({'ok': True, 'gasto': gasto.to_dict()}), 201


# ── Editar assinatura ──────────────────────────────────────────────────────────

@admin_bp.route('/api/admin/users/<int:uid>/subscription', methods=['PUT'])
@jwt_required
def admin_edit_subscription(uid):
    admin, err = _require_admin()
    if err: return err

    data   = request.get_json() or {}
    action = data.get('action')
    target = db.session.get(User, uid)
    if not target: return jsonify({'error': 'Usuário não encontrado'}), 404

    sub = target.subscription
    if not sub:
        sub = Subscription(user_id=target.id, plan='free', status='free')
        db.session.add(sub)

    today     = date.today()
    plan_days = int(os.environ.get('PLAN_DAYS', '30'))

    if action == 'activate_pro':
        days = int(data.get('days', plan_days))
        base = sub.expiry_date if (sub.expiry_date and sub.expiry_date.date() > today) else datetime.now(timezone.utc)
        sub.plan = 'pro'; sub.status = 'active'; sub.expiry_date = base + timedelta(days=days)
        detail = f'PRO {days}d → {target.email}'
    elif action == 'activate_lifetime':
        sub.plan = 'pro'; sub.status = 'lifetime'; sub.expiry_date = None
        detail = f'Lifetime → {target.email}'
    elif action == 'activate_trial':
        days = int(data.get('days', 7))
        if days < 1: return jsonify({'error': 'Mínimo 1 dia para trial'}), 400
        days = min(days, 30)
        sub.plan = 'pro'; sub.status = 'trial'
        sub.expiry_date = datetime.now(timezone.utc) + timedelta(days=days)
        detail = f'Trial {days}d → {target.email}'
    elif action == 'add_days':
        days = int(data.get('days', plan_days))
        base = sub.expiry_date if (sub.expiry_date and sub.expiry_date.date() > today) else datetime.now(timezone.utc)
        sub.plan = 'pro'; sub.status = 'active'; sub.expiry_date = base + timedelta(days=days)
        detail = f'+{days}d → {target.email}'
    elif action == 'revoke':
        sub.plan = 'free'; sub.status = 'free'; sub.expiry_date = None
        detail = f'Revogado → {target.email}'
    else:
        return jsonify({'error': 'Ação inválida'}), 400

    db.session.commit()
    _log(admin, action, target_id=uid, detail=detail)
    return jsonify({'ok': True, 'subscription': {
        'plan': sub.plan, 'status': sub.status,
        'expires_at': sub.expiry_date.isoformat() if sub.expiry_date else None,
    }})


# ── Reset de Senha pelo Admin ─────────────────────────────────────────────────

@admin_bp.route('/api/admin/users/<int:uid>/reset-password', methods=['POST'])
@jwt_required
def admin_reset_password_for_user(uid):
    admin, err = _require_admin()
    if err: return err

    target = db.session.get(User, uid)
    if not target: return jsonify({'error': 'Usuário não encontrado'}), 404

    import secrets, hashlib
    token = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(hours=2)
    target.reset_token = hashlib.sha256(token.encode()).hexdigest()
    target.reset_token_expires = expires
    db.session.commit()

    reset_link = f"mototracker://reset-password?token={token}"
    app_url = os.environ.get('APP_URL', 'http://localhost:5000')
    fallback_link = f"{app_url}/reset-password?token={token}"
    html = f"""
    <div style="font-family:sans-serif;max-width:480px;margin:auto;background:#111;color:#fff;padding:32px;border-radius:12px">
      <h1 style="color:#FFD100;margin-bottom:8px">🛵 Moto Tracker</h1>
      <p style="color:#999">O administrador solicitou a redefinição de senha para sua conta.</p>
      <a href="{reset_link}" style="display:inline-block;background:#FFD100;color:#000;font-weight:900;padding:14px 28px;border-radius:8px;text-decoration:none;margin:16px 0">
        REDEFINIR SENHA NO APP
      </a>
      <p style="color:#666;font-size:12px">Se o botão acima não abrir o app, <a href="{fallback_link}" style="color:#FFD100">clique aqui</a>.</p>
      <p style="color:#666;font-size:12px">Link válido por 2 horas. Se não foi você, ignore este email.</p>
    </div>
    """
    try:
        from app import send_email
        send_email(target.email, "Redefinição de senha — Suporte Moto Tracker", html)
        _log(admin, 'reset_password', target_id=uid, detail=f'Reset enviado para {target.email}')
        return jsonify({'ok': True, 'message': 'Email de reset enviado com sucesso.'})
    except Exception as e:
        return jsonify({'error': f'Falha ao enviar email: {str(e)}'}), 500


@admin_bp.route('/api/admin/users/<int:uid>/activity')
@jwt_required
def admin_user_activity(uid):
    _, err = _require_admin()
    if err: return err

    u = db.session.get(User, uid)
    if not u: return jsonify({'error': 'Usuário não encontrado'}), 404

    # Busca as últimas atividades do usuário
    limit = 50
    entries = Entry.query.filter_by(user_id=uid).order_by(Entry.created_at.desc()).limit(limit).all()
    gastos = Gasto.query.filter_by(user_id=uid).order_by(Gasto.created_at.desc()).limit(limit).all()
    maintenance = MaintenanceLog.query.filter_by(user_id=uid).order_by(MaintenanceLog.created_at.desc()).limit(limit).all()
    tickets = SupportTicket.query.filter_by(user_id=uid).order_by(SupportTicket.created_at.desc()).limit(limit).all()
    admin_logs = AdminLog.query.filter_by(target_id=uid).order_by(AdminLog.created_at.desc()).limit(limit).all()
    admin_ids = {al.admin_id for al in admin_logs if al.admin_id}
    admin_lookup = {}
    if admin_ids:
        admin_rows = User.query.filter(User.id.in_(admin_ids)).with_entities(User.id, User.email).all()
        admin_lookup = {admin_id: email for admin_id, email in admin_rows}

    timeline = []
    for e in entries:
        timeline.append({
            'type': 'entry',
            'title': f'Registrou corrida: R$ {e.valor:.2f}',
            'date': e.created_at.isoformat() if e.created_at else None,
            'detail': f'Trip: {e.trip} km'
        })
    for g in gastos:
        timeline.append({
            'type': 'gasto',
            'title': f'Registrou abastecimento: R$ {g.valor:.2f}',
            'date': g.created_at.isoformat() if g.created_at else None,
            'detail': f'Litros: {g.litros}'
        })
    for m in maintenance:
        timeline.append({
            'type': 'maintenance',
            'title': f'Manutenção: {m.part_name}',
            'date': m.created_at.isoformat() if m.created_at else None,
            'detail': f'Custo: R$ {m.custo:.2f}'
        })
    for t in tickets:
        timeline.append({
            'type': 'ticket',
            'title': f'Abriu chamado: {t.subject}',
            'date': t.created_at.isoformat() if t.created_at else None,
            'detail': f'Status: {t.status}'
        })
    for al in admin_logs:
        timeline.append({
            'type': 'admin',
            'title': f'Ação Admin: {al.action}',
            'date': al.created_at.isoformat() if al.created_at else None,
            'detail': f'Por: {admin_lookup.get(al.admin_id, "Admin")} - {al.detail}'
        })

    # Ordena por data decrescente
    timeline.sort(key=lambda x: x['date'] or '', reverse=True)

    return jsonify({
        'ok': True,
        'user': {'id': u.id, 'email': u.email, 'name': u.name},
        'timeline': timeline[:limit]
    })


# ── Ban / Delete ───────────────────────────────────────────────────────────────

@admin_bp.route('/api/admin/users/<int:uid>/ban', methods=['POST'])
@jwt_required
def admin_ban_user(uid):
    admin, err = _require_admin()
    if err: return err

    target = db.session.get(User, uid)
    if not target: return jsonify({'error': 'Usuário não encontrado'}), 404
    if target.is_admin: return jsonify({'error': 'Não é possível banir um admin'}), 400

    action = (request.get_json() or {}).get('action', 'ban')
    sub = target.subscription
    if not sub:
        sub = Subscription(user_id=target.id, plan='free', status='free')
        db.session.add(sub)

    if action == 'ban':
        sub.plan = 'free'; sub.status = 'banned'
        detail = f'Banido: {target.email}'
    else:
        sub.plan = 'free'; sub.status = 'free'
        detail = f'Desbanido: {target.email}'

    db.session.commit()
    _log(admin, action, target_id=uid, detail=detail)
    return jsonify({'ok': True, 'status': sub.status})


@admin_bp.route('/api/admin/users/<int:uid>', methods=['DELETE'])
@jwt_required
def admin_delete_user(uid):
    admin, err = _require_admin()
    if err: return err

    target = db.session.get(User, uid)
    if not target: return jsonify({'error': 'Usuário não encontrado'}), 404
    if target.is_admin: return jsonify({'error': 'Não é possível deletar um admin'}), 400

    email = target.email
    db.session.delete(target)
    db.session.commit()
    _log(admin, 'delete', target_id=uid, detail=f'Deletado: {email}')
    return jsonify({'ok': True})


# ── Impersonar ─────────────────────────────────────────────────────────────────

@admin_bp.route('/api/admin/users/<int:uid>/impersonate', methods=['POST'])
@jwt_required
def admin_impersonate(uid):
    admin, err = _require_admin()
    if err: return err

    if not _admin_feature_flags()['impersonation_enabled']:
        _log(admin, 'impersonate_blocked', target_id=uid, detail='Tentativa bloqueada: impersonacao desativada')
        return jsonify({
            'error': 'Impersonacao desativada. Habilite ADMIN_ENABLE_IMPERSONATION=true somente durante diagnostico controlado.'
        }), 403

    target = db.session.get(User, uid)
    if not target: return jsonify({'error': 'Usuário não encontrado'}), 404

    token = make_token(
        target.id,
        is_admin=target.is_admin,
        expires_in=timedelta(minutes=15),
        extra_claims={'impersonated_by': admin.id},
    )
    _log(admin, 'impersonate', target_id=uid, detail=f'Impersonou {target.email}')
    return jsonify({
        'ok': True, 'token': token, 'expires_in': '15 minutos',
        'user': {'id': target.id, 'email': target.email, 'name': target.name},
    })


# ── Push Token (app → servidor) ────────────────────────────────────────────────

@admin_bp.route('/api/me/push-token', methods=['POST'])
@jwt_required
def save_push_token():
    """Chamado pelo app ao abrir para registrar o Expo push token."""
    user = current_user()
    if not user:
        return jsonify({'error': 'Não autenticado'}), 401

    token = (request.get_json() or {}).get('token', '')
    token = str(token).strip()
    if token:
        import re
        is_expo_format = re.match(r'^(ExponentPushToken|ExpoPushToken)\[[^\]]+\]$', token) is not None
        is_generic_valid = (' ' not in token) and (len(token) >= 20)
        if not (is_expo_format or is_generic_valid):
            return jsonify({'error': 'Formato de push token inválido'}), 400
        user.push_token = token
        db.session.commit()
    return jsonify({'ok': True})


# ── Push Notifications (admin → usuários) ─────────────────────────────────────

@admin_bp.route('/api/admin/push/stats')
@jwt_required
def admin_push_stats():
    _, err = _require_admin()
    if err: return err

    total_users = User.query.count()
    total = User.query.filter(User.push_token != None, User.push_token != '').count()
    pro_total = db.session.query(User).join(Subscription).filter(
        Subscription.plan == 'pro',
        Subscription.status.in_(['active', 'trial', 'lifetime'])
    ).count()
    pro   = db.session.query(User).join(Subscription).filter(
        User.push_token != None, User.push_token != '',
        Subscription.plan == 'pro',
        Subscription.status.in_(['active', 'trial', 'lifetime'])
    ).count()
    expired_total = db.session.query(User).join(Subscription).filter(
        Subscription.status == 'expired'
    ).count()
    expired = db.session.query(User).join(Subscription).filter(
        User.push_token != None, User.push_token != '',
        Subscription.status == 'expired'
    ).count()
    free_total = max(total_users - pro_total - expired_total, 0)
    free = total - pro - expired
    return jsonify({
        'total': total,
        'pro': pro,
        'free': free if free > 0 else 0,
        'expired': expired,
        'without_token': max(total_users - total, 0),
        'pro_without_token': max(pro_total - pro, 0),
        'free_without_token': max(free_total - (free if free > 0 else 0), 0),
        'expired_without_token': max(expired_total - expired, 0),
    })


@admin_bp.route('/api/admin/push/send', methods=['POST'])
@jwt_required
def admin_push_send():
    admin, err = _require_admin()
    if err: return err

    data    = request.get_json() or {}
    title   = data.get('title', '').strip()
    body    = data.get('body', '').strip()
    segment = data.get('segment', 'all')
    token   = data.get('expo_token', '').strip()

    if not title or not body:
        return jsonify({'error': 'Título e mensagem são obrigatórios'}), 400

    tokens = []
    segment_total = 0
    without_token = 0
    if token:
        tokens = [token]
    else:
        base_q = User.query
        if segment == 'pro':
            base_q = base_q.join(Subscription).filter(
                Subscription.plan == 'pro',
                Subscription.status.in_(['active', 'trial', 'lifetime'])
            )
        elif segment == 'free':
            base_q = base_q.outerjoin(Subscription).filter(
                db.or_(Subscription.plan == 'free', Subscription.plan == None, Subscription.status == 'free')
            )
        elif segment == 'expired':
            base_q = base_q.join(Subscription).filter(
                Subscription.status == 'expired'
            )
        segment_total = base_q.count()
        users = base_q.filter(User.push_token != None, User.push_token != '').all()
        without_token = max(segment_total - len(users), 0)
        tokens = list({u.push_token for u in users if u.push_token})

    if not tokens:
        return jsonify({
            'ok': True,
            'sent': 0,
            'total_tokens': 0,
            'segment_total_users': segment_total,
            'without_token': without_token,
            'note': 'Nenhum token encontrado para este segmento.'
        })

    sent, errors, tickets = 0, [], []
    for i in range(0, len(tokens), 100):
        batch    = tokens[i:i + 100]
        messages = [{'to': t, 'title': title, 'body': body, 'sound': 'default'} for t in batch]
        try:
            req = urllib.request.Request(
                'https://exp.host/--/api/v2/push/send',
                data=json.dumps(messages).encode(),
                headers={'Content-Type': 'application/json', 'Accept': 'application/json'},
                method='POST'
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                resp_body = json.loads(resp.read().decode())
                # A Expo retorna HTTP 200 mesmo com tokens inválidos.
                # Os erros vêm em resp_body['data'] como lista de receipts.
                expo_data = resp_body.get('data', [])
                for idx, receipt in enumerate(expo_data):
                    status = receipt.get('status', '')
                    if status == 'ok':
                        sent += 1
                        ticket_id = receipt.get('id', '')
                        if ticket_id:
                            tickets.append(ticket_id)
                    else:
                        error_msg = receipt.get('message', 'unknown')
                        error_detail = receipt.get('details', {}).get('error', '')
                        failed_token = batch[idx] if idx < len(batch) else '?'
                        masked = f'{failed_token[:18]}...{failed_token[-6:]}' if len(failed_token) > 28 else failed_token
                        errors.append(f'{masked}: {error_detail or error_msg}')
                        # Se DeviceNotRegistered, limpa o token do usuário
                        if error_detail == 'DeviceNotRegistered':
                            bad_user = User.query.filter_by(push_token=failed_token).first()
                            if bad_user:
                                bad_user.push_token = None
                                db.session.commit()
                                current_app.logger.info(f'[push] Token removido para user_id={bad_user.id} (DeviceNotRegistered)')
        except Exception as e:
            errors.append(f'HTTP error: {str(e)}')

    _log(admin, 'push_sent', detail=f'"{title}" seg={segment} sent={sent} errors={len(errors)}')
    return jsonify({
        'ok': True,
        'sent': sent,
        'total_tokens': len(tokens),
        'segment_total_users': segment_total,
        'without_token': without_token,
        'errors': errors,
        'ticket_ids': tickets[:10],  # primeiros 10 para debug
    })


@admin_bp.route('/api/admin/push/test')
@jwt_required
def admin_push_test():
    """Envia 1 push de teste para um usuário e retorna a resposta BRUTA da Expo."""
    admin, err = _require_admin()
    if err: return err

    email = (request.args.get('email') or '').strip().lower()
    if not email:
        return jsonify({'error': 'Passe ?email=x@y.com'}), 400

    user = User.query.filter_by(email=email).first()
    if not user:
        return jsonify({'error': 'Usuário não encontrado'}), 404
    if not user.push_token:
        return jsonify({'error': 'Usuário sem push token salvo'}), 400

    message = [{
        'to': user.push_token,
        'title': '🔔 Teste Push',
        'body': 'Se você viu essa notificação, o push está funcionando!',
        'sound': 'default',
    }]

    try:
        req = urllib.request.Request(
            'https://exp.host/--/api/v2/push/send',
            data=json.dumps(message).encode(),
            headers={'Content-Type': 'application/json', 'Accept': 'application/json'},
            method='POST'
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode()
            resp_body = json.loads(raw)
            return jsonify({
                'ok': True,
                'token_used': user.push_token,
                'expo_http_status': resp.status,
                'expo_raw_response': resp_body,
            })
    except Exception as e:
        return jsonify({
            'ok': False,
            'token_used': user.push_token,
            'error': str(e),
        }), 500


# ── Config & Manutenção ────────────────────────────────────────────────────────

@admin_bp.route('/api/admin/config', methods=['GET'])
@jwt_required
def admin_get_config():
    _, err = _require_admin()
    if err: return err

    email_provider = os.environ.get('EMAIL_PROVIDER', 'resend').strip().lower()
    if email_provider == 'brave':
        email_provider = 'brevo'
    email_configured = bool(
        os.environ.get('RESEND_API_KEY', '')
        if email_provider == 'resend'
        else (os.environ.get('BREVO_API_KEY', '') or os.environ.get('BRAVE_API_KEY', ''))
    )

    return jsonify({
        'app_version':         _get_config('app_version',         os.environ.get('APP_VERSION', '1.0.0')),
        'app_version_preview': _get_config('app_version_preview', os.environ.get('APP_VERSION_PREVIEW', '1.0.0')),
        'min_version':         _get_config('min_version',         os.environ.get('MIN_VERSION', '1.0.0')),
        'maintenance_mode':  _get_config('maintenance_mode', 'false').lower() == 'true',
        'maintenance_msg':   _get_config('maintenance_msg', 'App em manutenção. Voltamos em breve! 🔧'),
        'maintenance_eta':   _get_config('maintenance_eta', ''),
        'latest_update_message_production': _get_config('latest_update_message_production', ''),
        'online_window_seconds': _safe_int(_get_config('online_window_seconds', os.environ.get('ONLINE_WINDOW_SECONDS', '300')), 300),
        'trial_days':        _safe_int(_get_config('trial_days', os.environ.get('TRIAL_DAYS', '7')), 7),
        'plan_price':        _safe_float(os.environ.get('PLAN_PRICE', '12.90'), 12.90),
        'plan_days':         _safe_int(os.environ.get('PLAN_DAYS', '30'), 30),
        'app_url':           os.environ.get('APP_URL', ''),
        'email_provider':    email_provider,
        'email_configured':  email_configured,
        'resend_configured': bool(os.environ.get('RESEND_API_KEY', '')),
    })


@admin_bp.route('/api/admin/config', methods=['PUT'])
@jwt_required
def admin_set_config():
    admin, err = _require_admin()
    if err: return err

    data    = request.get_json() or {}
    allowed = [
        'app_version',
        'app_version_preview',
        'min_version',
        'maintenance_mode',
        'maintenance_msg',
        'maintenance_eta',
        'online_window_seconds',
        'trial_days',
        'latest_update_message_production',
    ]
    changed = []
    for key in allowed:
        if key in data:
            if key == 'online_window_seconds':
                try:
                    secs = int(data[key])
                except Exception:
                    return jsonify({'error': 'online_window_seconds inválido'}), 400
                if secs < 60 or secs > 3600:
                    return jsonify({'error': 'online_window_seconds deve estar entre 60 e 3600'}), 400
                _set_config(key, secs)
            elif key == 'trial_days':
                try:
                    days = int(data[key])
                except Exception:
                    return jsonify({'error': 'trial_days invalido'}), 400
                if days < 1 or days > 30:
                    return jsonify({'error': 'trial_days deve estar entre 1 e 30'}), 400
                _set_config(key, days)
            elif key == 'latest_update_message_production':
                value = str(data[key] or '').strip()
                if len(value) > 240:
                    return jsonify({'error': 'latest_update_message_production deve ter ate 240 caracteres'}), 400
                _set_config(key, value)
            else:
                _set_config(key, data[key])
            changed.append(key)

    if changed:
        action = 'maintenance_on'  if data.get('maintenance_mode') == 'true' else \
                 'maintenance_off' if data.get('maintenance_mode') == 'false' else 'config_update'
        _log(admin, action, detail=f'Atualizou: {", ".join(changed)}')

    return jsonify({'ok': True, 'updated': changed})


@admin_bp.route('/api/app/status')
def app_status():
    """Rota chamada pelo app ao iniciar para checar manutenção e versão mínima."""
    branch = (request.args.get('branch') or '').strip().lower()
    if branch not in ('production', 'preview'):
        branch = 'production'
    version_key = 'app_version' if branch == 'production' else 'app_version_preview'
    maintenance = _get_config('maintenance_mode', 'false').lower() == 'true'
    latest_update_message = (
        _get_config(f'latest_update_message_{branch}', '')
        or _get_config('latest_update_message_production', '')
        or _get_config('latest_update_message', '')
        or _get_config('latest_update_message_preview', '')
    )
    return jsonify({
        'branch':          branch,
        'maintenance':     maintenance,
        'maintenance_msg': _get_config('maintenance_msg', '') if maintenance else '',
        'maintenance_eta': _get_config('maintenance_eta', '') if maintenance else '',
        'min_version':     _get_config('min_version', os.environ.get('MIN_VERSION', '1.0.0')),
        'current_version': _get_config(version_key, os.environ.get('APP_VERSION', '1.0.0')),
        'latest_update_message': latest_update_message,
    })


@admin_bp.route('/api/admin/trigger-expire-subs', methods=['POST'])
@jwt_required
def admin_trigger_expire_subs():
    admin, err = _require_admin()
    if err: return err
    try:
        from app import dispatch_task, expire_subscriptions_task
        try:
            dispatch_task(expire_subscriptions_task)
            msg = 'Varredura de expiração disparada em background'
        except Exception:
            # Fallback to synchronous execution if Redis/Celery is not running
            expire_subscriptions_task()
            msg = 'Varredura de expiração executada em modo síncrono (Redis offline)'

        _log(admin, 'expire_subs', detail='Disparou varredura de expiração manual')
        return jsonify({'ok': True, 'msg': msg})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500


# ── Logs de atividade ──────────────────────────────────────────────────────────

@admin_bp.route('/api/admin/logs')
@jwt_required
def admin_get_logs():
    _, err = _require_admin()
    if err: return err

    page     = max(_safe_int(request.args.get('page', 1), 1), 1)
    per_page = min(max(_safe_int(request.args.get('per_page', 30), 30), 1), 100)
    action_f = request.args.get('action', '')
    target_id_f = request.args.get('target_id', '')

    query = AdminLog.query
    if action_f:
        query = query.filter(AdminLog.action == action_f)
    if target_id_f:
        try:
            tid = int(target_id_f)
            query = query.filter(AdminLog.target_id == tid)
        except ValueError:
            pass
    query = query.order_by(AdminLog.created_at.desc())
    total = query.count()
    logs  = query.offset((page - 1) * per_page).limit(per_page).all()
    user_ids = {
        user_id
        for log in logs
        for user_id in (log.admin_id, log.target_id)
        if user_id
    }
    user_lookup = {}
    if user_ids:
        user_rows = User.query.filter(User.id.in_(user_ids)).with_entities(User.id, User.email).all()
        user_lookup = {user_id: email for user_id, email in user_rows}

    result = []
    for log in logs:
        d = log.to_dict()
        d['detail'] = _mask_emails_in_text(d.get('detail'))
        d['admin_email']  = user_lookup.get(log.admin_id, '?')
        d['target_email'] = _mask_email(user_lookup.get(log.target_id)) if log.target_id else None
        result.append(d)

    return jsonify({'logs': result, 'total': total, 'page': page,
                    'pages': max(1, (total + per_page - 1) // per_page)})


@admin_bp.route('/api/admin/export/logs')
@jwt_required
def admin_export_logs_csv():
    admin, err = _require_admin()
    if err: return err

    action_f = request.args.get('action', '')
    target_id_f = request.args.get('target_id', '')

    @stream_with_context
    def generate():
        output = io.StringIO()
        writer = csv.writer(output, quoting=csv.QUOTE_ALL)
        writer.writerow(['ID', 'Admin Email', 'Ação', 'Alvo Email', 'ID Alvo', 'Detalhe', 'IP', 'Data'])
        yield output.getvalue(); output.truncate(0); output.seek(0)

        query = AdminLog.query
        if action_f: query = query.filter(AdminLog.action == action_f)
        if target_id_f:
            try:
                tid = int(target_id_f)
                query = query.filter(AdminLog.target_id == tid)
            except ValueError:
                pass
        query = query.order_by(AdminLog.created_at.desc())

        # Load users in memory to optimize
        users_cache = {}
        def get_email(uid):
            if not uid: return ''
            if uid not in users_cache:
                u = db.session.get(User, uid)
                users_cache[uid] = u.email if u else '?'
            return users_cache[uid]

        for log in query.yield_per(200):
            writer.writerow([
                log.id,
                get_email(log.admin_id),
                log.action,
                _mask_email(get_email(log.target_id)) if log.target_id else '',
                log.target_id or '',
                _mask_emails_in_text(log.detail),
                _mask_ip(log.ip),
                log.created_at.strftime('%d/%m/%Y %H:%M:%S') if log.created_at else ''
            ])
            yield output.getvalue(); output.truncate(0); output.seek(0)

    _log(admin, 'export_csv', detail='Exportou Logs de Auditoria CSV')
    fname = f'logs_{datetime.now().strftime("%Y%m%d_%H%M%S")}.csv'
    return Response(generate(), mimetype='text/csv; charset=utf-8',
        headers={'Content-Disposition': f'attachment; filename={fname}', 'X-Accel-Buffering': 'no'})


@admin_bp.route('/api/admin/logs/stats')
@jwt_required
def admin_logs_stats():
    _, err = _require_admin()
    if err: return err

    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    return jsonify({
        'actions_today': AdminLog.query.filter(AdminLog.created_at >= today_start).count(),
        'bans_month':    AdminLog.query.filter(AdminLog.action == 'ban', AdminLog.created_at >= month_start).count(),
        'plans_month':   AdminLog.query.filter(
            AdminLog.action.in_(['activate_pro', 'activate_lifetime', 'activate_trial', 'add_days']),
            AdminLog.created_at >= month_start
        ).count(),
    })


# ── Device Trials ──────────────────────────────────────────────────────────────

@admin_bp.route('/api/admin/device-trials')
@jwt_required
def admin_device_trials():
    _, err = _require_admin()
    if err: return err

    total  = DeviceTrial.query.count()
    recent = DeviceTrial.query.order_by(DeviceTrial.used_at.desc()).limit(20).all()
    return jsonify({
        'total': total,
        'recent': [{
            'device_id': d.device_id[:16] + '...',
            'user_id':   d.user_id,
            'used_at':   d.used_at.isoformat() if d.used_at else None,
        } for d in recent]
    })


# ── Deploy via GitHub Actions ──────────────────────────────────────────────────

@admin_bp.route('/api/admin/deploy', methods=['POST'])
@jwt_required
def admin_deploy():
    admin, err = _require_admin()
    if err: return err

    return jsonify({
        'error': 'Atualizacoes OTA foram desativadas. Gere uma AAB e publique pela Play Store.'
    }), 410

    data    = request.get_json() or {}
    message = data.get('message', 'Atualização via painel admin').strip()
    target  = _release_target(data.get('branch', 'production'))
    branch  = target['channel']
    version_bump = (data.get('version_bump') or '').strip().lower()

    if version_bump not in ('major', 'minor', 'patch', 'none'):
        return jsonify({'error': 'Selecione o tipo de versão: major, minor, patch ou none.'}), 400

    # Versão personalizada (override manual — permite voltar para versão anterior)
    target_version = (data.get('target_version') or '').strip()

    # Each branch keeps its own independent SemVer counter
    version_key = 'app_version' if branch == 'production' else 'app_version_preview'
    current_version = _normalize_semver(
        _get_config(version_key, os.environ.get('APP_VERSION', '1.0.0')),
        '1.0.0'
    )

    if target_version:
        # Override manual: valida e usa a versão informada diretamente
        if not _SEMVER_RE.match(target_version):
            return jsonify({'error': f'Versão personalizada inválida: use o formato X.Y.Z'}), 400
        deployed_version = _normalize_semver(target_version, current_version)
    elif version_bump == 'none':
        # Manter versão atual — apenas republica sem avançar o contador
        deployed_version = current_version
    else:
        deployed_version = _bump_semver(current_version, version_bump)

    next_version_suggestion = _bump_semver(deployed_version, 'patch') if version_bump != 'none' else current_version

    github_token, github_token_source = _get_github_actions_token()
    github_repo  = _github_repo()
    if not github_token:
        return _github_actions_config_error()

    if not github_token:
        return jsonify({'error': 'GITHUB_ACTIONS_TOKEN não configurado no backend.'}), 500

    try:
        payload = {
            'ref': target['git_ref'],
            'inputs': {'action': 'update', 'message': message}
        }

        with _github_api_request(
            f'https://api.github.com/repos/{github_repo}/actions/workflows/{target["workflow"]}/dispatches',
            github_token,
            method='POST',
            payload=payload,
        ) as resp:
            status = resp.status

        # Só persiste a versão se ela realmente mudou
        if deployed_version != current_version:
            _set_config(version_key, deployed_version)
        _set_config(f'latest_update_message_{branch}', message)
        _log(
            admin,
            'deploy',
            detail=f'Deploy disparado: "{message}" → branch={branch} · bump={version_bump} · version={deployed_version}'
        )
        return jsonify({
            'ok': True,
            'message': message,
            'branch': branch,
            'version_bump': version_bump,
            'previous_version': current_version,
            'deployed_version': deployed_version,
            'next_version_suggestion': next_version_suggestion,
            'github_status': status
        })

    except urllib.error.HTTPError as e:
        return jsonify({'error': f'GitHub API erro {e.code}: {e.read().decode()}'}), 500
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/admin/deploy/status')
@jwt_required
def admin_deploy_status():
    _, err = _require_admin()
    if err: return err

    github_token, _ = _get_github_actions_token()
    github_repo  = _github_repo()
    if not github_token:
        return _github_actions_config_error()

    if not github_token:
        return jsonify({'error': 'GITHUB_ACTIONS_TOKEN não configurado.'}), 500

    try:
        raw_runs = _fetch_workflow_runs(
            github_repo,
            github_token,
            [
                _release_target('preview')['workflow'],
                _release_target('production')['workflow'],
            ],
            per_page=5,
        )

        runs = []
        for item in raw_runs:
            action = _workflow_action_from_run(item)
            if action != 'update':
                continue

            branch = _workflow_channel_from_name(item.get('_workflow'))
            target = _release_target(branch)
            runs.append({
                'id':         item['id'],
                'status':     item['status'],
                'conclusion': item['conclusion'],
                'message':    item.get('display_title') or item.get('name') or 'Deploy',
                'created_at': item['created_at'],
                'url':        item['html_url'],
                'branch':     branch,
                'git_ref':    target['git_ref'],
                'workflow':   item.get('_workflow'),
            })

        runs.sort(key=lambda run: str(run.get('created_at') or ''), reverse=True)
        return jsonify({'ok': True, 'runs': runs[:5]})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ── Build APK via GitHub Actions ───────────────────────────────────────────────

@admin_bp.route('/api/admin/build', methods=['POST'])
@jwt_required
def admin_build():
    admin, err = _require_admin()
    if err: return err

    data = request.get_json() or {}
    profile = str(data.get('profile') or 'production').strip().lower()
    if profile == 'apk':
        profile = 'production'
    if profile not in ('preview', 'production'):
        return jsonify({'error': 'Perfil inválido. Use preview ou production.'}), 400

    target = _release_target(profile)
    profile = target['channel']
    github_token, _ = _get_github_actions_token()
    github_repo  = _github_repo()
    if not github_token:
        return _github_actions_config_error()

    if not github_token:
        return jsonify({'error': 'GITHUB_ACTIONS_TOKEN não configurado no backend.'}), 500

    try:
        payload = {
            'ref': target['git_ref'],
            'inputs': {'action': 'build'},
        }

        with _github_api_request(
            f'https://api.github.com/repos/{github_repo}/actions/workflows/{target["workflow"]}/dispatches',
            github_token,
            method='POST',
            payload=payload,
        ) as resp:
            status = resp.status

        _log(
            admin,
            'build',
            detail=(
                f'Build disparado: profile={profile} '
                f'git_ref={target["git_ref"]} workflow={target["workflow"]}'
            ),
        )
        return jsonify({
            'ok': True,
            'profile': profile,
            'git_ref': target['git_ref'],
            'workflow': target['workflow'],
            'github_status': status,
        })

    except urllib.error.HTTPError as e:
        return jsonify({'error': f'GitHub API erro {e.code}: {e.read().decode()}'}), 500
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@admin_bp.route('/api/admin/build/status')
@jwt_required
def admin_build_status():
    """Retorna builds recentes via GitHub Actions. Se concluída com sucesso, inclui artifacts para download."""
    _, err = _require_admin()
    if err: return err

    github_token, _ = _get_github_actions_token()
    github_repo  = _github_repo()
    if not github_token:
        return _github_actions_config_error()

    if not github_token:
        return jsonify({'error': 'GITHUB_ACTIONS_TOKEN não configurado no backend.'}), 500

    try:
        raw_runs = _fetch_workflow_runs(
            github_repo,
            github_token,
            [
                _release_target('preview')['workflow'],
                _release_target('production')['workflow'],
            ],
            per_page=5,
        )

        builds = []
        for r in raw_runs:
            action = _workflow_action_from_run(r)
            if action != 'build':
                continue

            channel = _workflow_channel_from_name(r.get('_workflow'))
            target = _release_target(channel)
            run_id     = r['id']
            status     = r['status']
            conclusion = r.get('conclusion')

            if status == 'completed' and conclusion == 'success':
                build_status = 'finished'
            elif status == 'in_progress':
                build_status = 'in-progress'
            elif status == 'queued':
                build_status = 'in-queue'
            elif status == 'completed' and conclusion == 'failure':
                build_status = 'errored'
            elif status == 'completed' and conclusion == 'cancelled':
                build_status = 'cancelled'
            else:
                build_status = status

            # Buscar artifact de download se a build finalizou com sucesso
            download_url = None
            if build_status == 'finished':
                try:
                    art_req = urllib.request.Request(
                        f'https://api.github.com/repos/{github_repo}/actions/runs/{run_id}/artifacts',
                        headers={
                            'Authorization': f'Bearer {github_token}',
                            'Accept': 'application/vnd.github+json',
                            'X-GitHub-Api-Version': '2022-11-28',
                        }
                    )
                    with urllib.request.urlopen(art_req, timeout=15) as art_resp:
                        art_result = json.loads(art_resp.read())
                    artifacts = art_result.get('artifacts', [])
                    if artifacts:
                        download_url = artifacts[0].get('archive_download_url')
                except Exception:
                    pass

            builds.append({
                'id':           str(run_id),
                'status':       build_status,
                'created_at':   r.get('created_at'),
                'completed_at': r.get('updated_at'),
                'download_url': download_url,
                'expires_at':   None,
                'url':          r.get('html_url'),
                'channel':      channel,
                'git_ref':      target['git_ref'],
                'workflow':     r.get('_workflow'),
            })

        builds.sort(key=lambda build: str(build.get('created_at') or ''), reverse=True)
        return jsonify({'ok': True, 'builds': builds[:5]})
    except Exception as e:
        return jsonify({'error': str(e)}), 500


# ── Export CSV Streaming ────────────────────────────────────────────────────────

@admin_bp.route('/api/admin/export/users')
@jwt_required
def admin_export_users_csv():
    admin, err = _require_admin()
    if err: return err

    search         = request.args.get('search', '').strip()
    status_f       = request.args.get('status', '').strip()
    admin_f        = request.args.get('admin', '').strip().lower()
    created_after  = request.args.get('created_after', '').strip()
    created_before = request.args.get('created_before', '').strip()

    @stream_with_context
    def generate():
        output = io.StringIO()
        writer = csv.writer(output, quoting=csv.QUOTE_ALL)
        writer.writerow(['ID', 'Email', 'Nome', 'Plano', 'Status', 'Expira', 'Cadastro', 'Push Token'])
        yield output.getvalue(); output.truncate(0); output.seek(0)

        q = User.query.outerjoin(Subscription)
        if search:
            search_filters = [
                User.email.ilike(f'%{search}%'),
                User.name.ilike(f'%{search}%'),
            ]
            normalized_public_id = search.upper()
            if normalized_public_id.startswith('MT-'):
                public_id_number = normalized_public_id.replace('MT-', '', 1).strip()
                if public_id_number.isdigit():
                    search_filters.append(User.id == int(public_id_number))
            elif search.isdigit():
                search_filters.append(User.id == int(search))
            q = q.filter(db.or_(*search_filters))
        if status_f:
            q = q.filter(Subscription.status == status_f)
        if admin_f in ('1', 'true', 'yes', 'admin'):
            q = q.filter(User.is_admin == True)
        elif admin_f in ('0', 'false', 'no', 'user'):
            q = q.filter(User.is_admin == False)
        if created_after:
            q = q.filter(User.created_at >= created_after)
        if created_before:
            q = q.filter(User.created_at <= created_before)
        q = q.order_by(User.created_at.desc())

        for u in q.yield_per(200):
            sub = u.subscription
            writer.writerow([
                u.public_id, u.email, u.name or '',
                sub.plan        if sub else 'free',
                sub.status      if sub else 'free',
                sub.expiry_date.strftime('%d/%m/%Y') if sub and sub.expiry_date else '',
                u.created_at.strftime('%d/%m/%Y')    if u.created_at else '',
                'Sim' if u.push_token else 'Nao',
            ])
            yield output.getvalue(); output.truncate(0); output.seek(0)

    _log(admin, 'export_csv', detail=f'Exportou CSV (status={status_f}, search={search})')
    fname = f'usuarios_{datetime.now().strftime("%Y%m%d_%H%M%S")}.csv'
    return Response(generate(), mimetype='text/csv; charset=utf-8',
        headers={'Content-Disposition': f'attachment; filename={fname}', 'X-Accel-Buffering': 'no'})


# ── Waitlist ───────────────────────────────────────────────────────────────────

@admin_bp.route('/api/admin/waitlist')
@jwt_required
def admin_waitlist():
    admin, err = _require_admin()
    if err: return err
    if not _HAS_WAITLIST:
        return jsonify({'error': 'Modelo Waitlist não encontrado'}), 501

    page     = int(request.args.get('page', 1))
    per_page = int(request.args.get('per_page', 50))
    search   = request.args.get('search', '').strip()

    q = Waitlist.query
    if search:
        like = f'%{search}%'
        q = q.filter(db.or_(
            Waitlist.name.ilike(like),
            Waitlist.email.ilike(like),
            Waitlist.platform.ilike(like)
        ))

    total   = q.count()
    entries = q.order_by(Waitlist.created_at.desc()).offset((page - 1) * per_page).limit(per_page).all()

    return jsonify({
        'ok':      True,
        'total':   total,
        'page':    page,
        'entries': [e.to_dict() for e in entries],
    })


@admin_bp.route('/api/admin/waitlist/export')
@jwt_required
def admin_waitlist_export():
    admin, err = _require_admin()
    if err: return err
    if not _HAS_WAITLIST:
        return jsonify({'error': 'Modelo Waitlist não encontrado'}), 501

    entries = Waitlist.query.order_by(Waitlist.created_at.asc()).all()
    lines   = ['id,nome,email,plataforma,data']
    for e in entries:
        dt = e.created_at.strftime('%d/%m/%Y %H:%M') if e.created_at else ''
        lines.append(f'{e.id},"{e.name}","{e.email}","{e.platform}","{dt}"')

    _log(admin, 'export_csv', detail='Exportou Waitlist CSV')
    return Response(
        '\n'.join(lines),
        mimetype='text/csv',
        headers={'Content-Disposition': 'attachment; filename=waitlist.csv'}
    )


@admin_bp.route('/api/admin/waitlist/<int:wid>/invite', methods=['POST'])
@jwt_required
def admin_waitlist_invite(wid):
    admin, err = _require_admin()
    if err: return err

    entry = db.session.get(Waitlist, wid)
    if not entry:
        return jsonify({'error': 'Registro não encontrado'}), 404

    campaign = EmailCampaign.query.filter_by(trigger_type='waitlist_invite', active=True).first()
    if not campaign:
        return jsonify({'error': 'Template de email (waitlist_invite) não configurado ou inativo.'}), 400

    subject = campaign.subject
    body_html = campaign.body_html
    provider = os.environ.get('EMAIL_PROVIDER', 'resend').strip().lower()
    if provider == 'brave':
        provider = 'brevo'
    key_present = bool(
        os.environ.get('RESEND_API_KEY', '')
        if provider == 'resend'
        else (os.environ.get('BREVO_API_KEY', '') or os.environ.get('BRAVE_API_KEY', ''))
    )
    
    if '{{name}}' in body_html:
        body_html = body_html.replace('{{name}}', entry.name or 'Motorista')
    if subject and '{{name}}' in subject:
        subject = subject.replace('{{name}}', entry.name or 'Motorista')

    try:
        from app import dispatch_task, send_email_task
        try:
            res = dispatch_task(send_email_task, entry.email, subject, body_html)
        except Exception:
            try:
                res = send_email_task(entry.email, subject, body_html)
            except Exception as inner_e:
                current_app.logger.error(f"Erro síncrono no envio de e-mail: {inner_e}")
                return jsonify({
                    'error': f'Falha ao enviar email via {provider}.',
                    'details': str(inner_e),
                    'provider': provider,
                    'provider_key_configured': key_present,
                }), 500
            
        if res is False:
             return jsonify({
                 'error': f'Falha na API de envio via {provider}.',
                 'provider': provider,
                 'provider_key_configured': key_present,
                 'hint': 'Verifique EMAIL_PROVIDER, chave API e EMAIL_FROM. Veja logs [EMAIL] no backend para o detalhe HTTP.',
             }), 500
    except Exception as e:
        import traceback
        current_app.logger.error(
            "Erro ao disparar convite waitlist para %s: %s\n%s",
            _mask_email(entry.email),
            e,
            traceback.format_exc(),
        )
        return jsonify({'error': f'Falha ao enfileirar o envio do e-mail: {str(e)}'}), 500

    _log(admin, 'invite', target_id=wid, detail=f'Convite enviado para: {entry.email}')
    return jsonify({'ok': True})


@admin_bp.route('/api/admin/waitlist/<int:wid>', methods=['DELETE'])
@jwt_required
def admin_waitlist_delete(wid):
    admin, err = _require_admin()
    if err: return err
    if not _HAS_WAITLIST:
        return jsonify({'error': 'Modelo Waitlist não encontrado'}), 501

    entry = db.session.get(Waitlist, wid)
    if not entry:
        return jsonify({'error': 'Registro não encontrado'}), 404
    db.session.delete(entry)
    db.session.commit()
    _log(admin, 'delete', detail=f'Waitlist removido: {entry.email}')
    return jsonify({'ok': True})


# ── Criar índices de performance ───────────────────────────────────────────────

@admin_bp.route('/api/admin/create-indexes', methods=['POST'])
@jwt_required
def admin_create_indexes():
    admin, err = _require_admin()
    if err: return err

    from sqlalchemy import text
    indexes = [
        "CREATE INDEX IF NOT EXISTS idx_sub_status      ON subscriptions (status)",
        "CREATE INDEX IF NOT EXISTS idx_sub_plan_status ON subscriptions (plan, status)",
        "CREATE INDEX IF NOT EXISTS idx_user_created_at ON users (created_at DESC)",
        "CREATE INDEX IF NOT EXISTS idx_user_email      ON users (email)",
        "CREATE INDEX IF NOT EXISTS idx_entry_user_date ON entries (user_id, date)",
        "CREATE INDEX IF NOT EXISTS idx_gasto_user_date ON gastos (user_id, date)",
        "CREATE INDEX IF NOT EXISTS idx_adminlog_created ON admin_logs (created_at DESC)",
    ]
    results = []
    try:
        with db.engine.connect() as conn:
            for sql in indexes:
                try:
                    conn.execute(text(sql))
                    name = sql.split('idx')[1].split(' ON')[0].strip()
                    results.append({'ok': True, 'index': f'idx{name}'})
                except Exception as e:
                    results.append({'ok': False, 'err': str(e)})
            conn.commit()
        _log(admin, 'create_indexes', detail=f'{len(indexes)} índices criados/verificados')
        return jsonify({'ok': True, 'results': results})
    except Exception as e:
        return jsonify({'ok': False, 'error': str(e)}), 500


# ── ROUND 8: Cupons & Receita ──────────────────────────────────────────────────

@admin_bp.route('/api/admin/coupons', methods=['GET'])
@jwt_required
def admin_get_coupons():
    admin, err = _require_admin()
    if err: return err
    coupons = Coupon.query.order_by(Coupon.created_at.desc()).all()
    return jsonify({'ok': True, 'coupons': [c.to_dict() for c in coupons]})

@admin_bp.route('/api/admin/coupons', methods=['POST'])
@jwt_required
def admin_create_coupon():
    admin, err = _require_admin()
    if err: return err
    data = request.json or {}

    code = data.get('code', '').strip().upper()
    dct  = int(data.get('discount_pct', 0))
    uses = int(data.get('max_uses', 0))
    exp  = data.get('expires_at') # YYYY-MM-DD ou dict ISO

    if not code or dct <= 0 or dct > 100:
        return jsonify({'error': 'Código ou desconto percentual inválido.'}), 400

    if Coupon.query.filter_by(code=code).first():
        return jsonify({'error': 'Já existe um cupom com este código.'}), 400

    expires = None
    if exp:
        try: expires = datetime.fromisoformat(exp.replace('Z', '+00:00'))
        except: pass

    coupon = Coupon(code=code, discount_pct=dct, max_uses=uses, expires_at=expires, active=True)
    db.session.add(coupon)
    db.session.commit()

    _log(admin, 'create_coupon', detail=f'Criou cupom {code} ({dct}%)')
    return jsonify({'ok': True, 'coupon': coupon.to_dict()})

@admin_bp.route('/api/admin/coupons/<code>/toggle', methods=['POST'])
@jwt_required
def admin_toggle_coupon(code):
    admin, err = _require_admin()
    if err: return err
    coupon = Coupon.query.filter_by(code=code).first_or_404()
    coupon.active = not coupon.active
    db.session.commit()
    _log(admin, 'toggle_coupon', detail=f'Alternou cupom {code} -> {coupon.active}')
    return jsonify({'ok': True, 'active': coupon.active})


@admin_bp.route('/api/admin/trial-discount-alerts', methods=['GET'])
@jwt_required
def admin_trial_discount_alerts():
    _, err = _require_admin()
    if err: return err

    days = _safe_int(request.args.get('days', 30), 30)
    days = min(max(days, 1), 365)
    now = datetime.now(timezone.utc)
    soon_limit = now + timedelta(days=days)

    expiring_rows = db.session.query(User, Subscription).join(Subscription).filter(
        Subscription.status == 'trial',
        Subscription.expiry_date != None,
        Subscription.expiry_date >= now,
        Subscription.expiry_date <= soon_limit
    ).order_by(Subscription.expiry_date.asc()).all()

    expired_rows = db.session.query(User, Subscription).join(Subscription).filter(
        Subscription.status == 'expired',
        Subscription.expiry_date != None,
        Subscription.expiry_date <= now,
        db.or_(Subscription.mp_subscription_id == None, Subscription.mp_subscription_id == '')
    ).order_by(Subscription.expiry_date.desc()).all()

    def _pack(user, sub, segment):
        days_to_expiry = None
        if sub.expiry_date:
            days_to_expiry = (sub.expiry_date.date() - now.date()).days
        return {
            'id': user.id,
            'public_id': user.public_id,
            'name': user.name or '',
            'email': user.email,
            'push_token': bool(user.push_token),
            'segment': segment,
            'days_to_expiry': days_to_expiry,
            'expires_at': sub.expiry_date.isoformat() if sub.expiry_date else None,
            'status': sub.status,
            'plan': sub.plan,
        }

    expiring = [_pack(u, s, 'expiring_soon') for u, s in expiring_rows]
    expired = [_pack(u, s, 'expired_no_subscription') for u, s in expired_rows]

    return jsonify({
        'ok': True,
        'days_window': days,
        'counts': {
            'expiring_soon': len(expiring),
            'expired_no_subscription': len(expired),
            'total': len(expiring) + len(expired),
        },
        'users': {
            'expiring_soon': expiring,
            'expired_no_subscription': expired,
        }
    })


@admin_bp.route('/api/admin/trial-discount-alerts/<int:uid>/launch-discount', methods=['POST'])
@jwt_required
def admin_launch_trial_discount(uid):
    admin, err = _require_admin()
    if err: return err

    target = db.session.get(User, uid)
    if not target:
        return jsonify({'error': 'Usuário não encontrado'}), 404

    sub = target.subscription
    if not sub:
        return jsonify({'error': 'Usuário sem assinatura encontrada'}), 400

    data = request.get_json() or {}
    discount_pct = int(data.get('discount_pct', 30))
    valid_days = int(data.get('valid_days', 7))
    send_push = bool(data.get('send_push', True))

    if discount_pct < 1 or discount_pct > 100:
        return jsonify({'error': 'Desconto inválido (1 a 100).'}), 400
    if valid_days < 1 or valid_days > 30:
        return jsonify({'error': 'Validade inválida (1 a 30 dias).'}), 400

    stamp = datetime.now(timezone.utc).strftime('%m%d%H%M')
    code = f'TRIAL{target.id}{discount_pct}{stamp}'.upper()[:30]
    while Coupon.query.filter_by(code=code).first():
        stamp = datetime.now(timezone.utc).strftime('%H%M%S')
        code = f'TRIAL{target.id}{discount_pct}{stamp}'.upper()[:30]

    expires_at = datetime.now(timezone.utc) + timedelta(days=valid_days)
    coupon = Coupon(
        code=code,
        discount_pct=discount_pct,
        max_uses=1,
        used_count=0,
        expires_at=expires_at,
        active=True
    )
    db.session.add(coupon)
    db.session.commit()
    _set_config(
        f'assigned_coupon_user_{target.id}',
        json.dumps({
            'code': code,
            'discount_pct': discount_pct,
            'expires_at': expires_at.isoformat(),
            'source': 'admin_trial_discount',
        })
    )

    push_sent = False
    if send_push and target.push_token:
        title = '🎁 Oferta especial para você'
        body = f'Cupom {code}: {discount_pct}% OFF por {valid_days} dias. Toque e aproveite!'
        try:
            req = urllib.request.Request(
                'https://exp.host/--/api/v2/push/send',
                data=json.dumps([{'to': target.push_token, 'title': title, 'body': body, 'sound': 'default'}]).encode(),
                headers={'Content-Type': 'application/json', 'Accept': 'application/json'},
                method='POST'
            )
            with urllib.request.urlopen(req, timeout=15):
                push_sent = True
        except Exception as e:
            current_app.logger.warning(f'[trial-discount] push falhou para user_id={uid}: {e}')

    _log(
        admin,
        'launch_trial_discount',
        target_id=uid,
        detail=f'Cupom {code} ({discount_pct}%/{valid_days}d) para {target.email}'
    )
    return jsonify({
        'ok': True,
        'coupon': coupon.to_dict(),
        'user': {'id': target.id, 'email': target.email, 'public_id': target.public_id},
        'push_sent': push_sent,
    })


@admin_bp.route('/api/admin/push/debug')
@jwt_required
def admin_push_debug():
    _, err = _require_admin()
    if err: return err

    user_id_raw = (request.args.get('user_id') or '').strip()
    public_id = (request.args.get('public_id') or '').strip().upper()
    email = (request.args.get('email') or '').strip().lower()
    target = None

    if user_id_raw.isdigit():
        target = db.session.get(User, int(user_id_raw))
    elif public_id.startswith('MT-'):
        try:
            uid = int(public_id.split('-', 1)[1])
            target = db.session.get(User, uid)
        except Exception:
            target = None
    elif email:
        target = User.query.filter_by(email=email).first()

    if not target:
        return jsonify({'error': 'Usuário não encontrado'}), 404

    push_token = (target.push_token or '').strip()
    token_masked = ''
    if push_token:
        token_masked = f'{push_token[:18]}...{push_token[-6:]}' if len(push_token) > 28 else push_token

    now_ts = int(datetime.now(timezone.utc).timestamp())
    online_window_seconds = int(_get_config('online_window_seconds', os.environ.get('ONLINE_WINDOW_SECONDS', '300')) or 300)
    row = db.session.get(AppConfig, f'presence_user_{target.id}')
    last_presence_ts = None
    if row and row.value:
        try:
            last_presence_ts = int(float(row.value))
        except Exception:
            last_presence_ts = None
    is_online = bool(last_presence_ts and (now_ts - last_presence_ts) <= online_window_seconds)
    return jsonify({
        'ok': True,
        'user': {
            'id': target.id,
            'public_id': target.public_id,
            'email': target.email,
            'has_push_token': bool(push_token),
            'push_token_masked': token_masked,
        },
        'presence': {
            'last_presence_ts': last_presence_ts,
            'is_online': is_online,
            'online_window_seconds': online_window_seconds,
        }
    })

# ── ROUND 8: E-mail Campaigns (Automação) ──────────────────────────────────────

@admin_bp.route('/api/admin/campaigns', methods=['GET'])
@jwt_required
def admin_get_campaigns():
    admin, err = _require_admin()
    if err: return err
    campaigns = EmailCampaign.query.all()
    return jsonify({'ok': True, 'campaigns': [c.to_dict() for c in campaigns]})

@admin_bp.route('/api/admin/campaigns', methods=['POST'])
@jwt_required
def admin_save_campaign():
    admin, err = _require_admin()
    if err: return err
    data = request.json or {}
    type_ = data.get('trigger_type')

    if not type_: return jsonify({'error': 'Tipo do gatilho é obrigatorio.'}), 400

    c = EmailCampaign.query.filter_by(trigger_type=type_).first()
    if not c:
        c = EmailCampaign(trigger_type=type_)
        db.session.add(c)

    c.subject   = data.get('subject', c.subject or '')
    c.body_html = data.get('body_html', c.body_html or '')
    
    # Check if active is present in data, otherwise default to True for new, or keep current for existing
    if 'active' in data:
        c.active = bool(data.get('active'))
    elif c.id is None: # New campaign
        c.active = True

    db.session.commit()
    _log(admin, 'save_campaign', detail=f'Editou Drip Campaign {type_}')
    return jsonify({'ok': True, 'campaign': c.to_dict()})


# ── ROUND 8: SUPORTE INBOX ─────────────────────────────────────────────────────

@admin_bp.route('/api/admin/tickets', methods=['GET'])
@jwt_required
def admin_get_tickets():
    admin, err = _require_admin()
    if err: return err

    status_filter = request.args.get('status', '') # open, replied, closed

    q = SupportTicket.query.options(
        selectinload(SupportTicket.user),
        selectinload(SupportTicket.messages),
    )
    if status_filter:
        q = q.filter_by(status=status_filter)

    tickets = q.order_by(SupportTicket.updated_at.desc()).all()

    res = []
    for t in tickets:
        data = t.to_dict()
        data['messages'] = [
            m.to_dict()
            for m in sorted(t.messages, key=lambda item: item.created_at or datetime.min.replace(tzinfo=timezone.utc))
        ]
        res.append(data)

    return jsonify({'ok': True, 'tickets': res})


@admin_bp.route('/api/admin/tickets/<int:ticket_id>', methods=['GET'])
@jwt_required
def admin_get_ticket(ticket_id):
    _, err = _require_admin()
    if err: return err

    ticket = db.session.get(SupportTicket, ticket_id)
    if not ticket:
        return jsonify({'error': 'Chamado não encontrado'}), 404

    data = ticket.to_dict()
    data['messages'] = [
        m.to_dict()
        for m in sorted(ticket.messages, key=lambda item: item.created_at or datetime.min.replace(tzinfo=timezone.utc))
    ]
    return jsonify({'ok': True, 'ticket': data})

@admin_bp.route('/api/admin/tickets/<int:ticket_id>/reply', methods=['POST'])
@jwt_required
def admin_reply_ticket(ticket_id):
    admin, err = _require_admin()
    if err: return err

    data = request.json or {}
    msg_text = data.get('message', '').strip()

    if not msg_text:
        return jsonify({'error': 'Mensagem vazia'}), 400

    t = db.session.get(SupportTicket, ticket_id)
    if not t:
        return jsonify({'error': 'Chamado não encontrado'}), 404

    msg = TicketMessage(
        ticket_id=t.id,
        sender='admin', # Flag de Admin
        message=msg_text
    )

    # Atualiza status para 'replied' para dar flag verde no App do usuário
    t.status = 'replied'

    db.session.add(msg)
    db.session.commit()

    # Notifica usuário por email assincronamente via Celery
    if t.user and t.user.email:
        subject_mail = f"[MotoTracker] Resposta ao Ticket #{t.id}: {t.subject}"
        body_mail = f"Olá, {t.user.name or 'Motorista'}!\n\nNossa equipe respondeu ao seu chamado ({t.subject}):\n\n\"{msg_text}\"\n\nAcesse o App do MotoTracker para continuar o atendimento.\nEquipe MotoTracker"
        try:
            from app import dispatch_task, send_email_task
            dispatch_task(send_email_task, t.user.email, subject_mail, body_mail)
        except Exception as e:
            current_app.logger.warning(f"Erro ao disparar email de ticket ao usuário: {e}")

    _log(admin, 'reply_ticket', detail=f'Respondeu ticket #{t.id} ({t.user.email if t.user else "User"})')
    return jsonify({'ok': True, 'message': msg.to_dict(), 'ticket_status': t.status})

@admin_bp.route('/api/admin/tickets/<int:ticket_id>/status', methods=['POST'])
@jwt_required
def admin_ticket_status(ticket_id):
    admin, err = _require_admin()
    if err: return err

    data = request.json or {}
    new_status = data.get('status', 'open')

    if new_status not in ['open', 'replied', 'closed']:
        return jsonify({'error': 'Status invalido'}), 400

    t = db.session.get(SupportTicket, ticket_id)
    if not t:
        return jsonify({'error': 'Chamado não encontrado'}), 404
    t.status = new_status
    db.session.commit()

    _log(admin, 'ticket_status', detail=f'Ticket #{t.id} alterado para {new_status}')
    return jsonify({'ok': True, 'status': t.status})
