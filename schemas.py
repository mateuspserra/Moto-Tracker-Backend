from typing import Optional
import re as _re
from email_validator import validate_email, EmailNotValidError

_DATE_RE = _re.compile(r'^\d{4}-\d{2}-\d{2}$')


# ── Validation helpers ────────────────────────────────────────────────────────

def validate_email_field(email: str) -> str:
    """Valida e normaliza um email."""
    if not email or not isinstance(email, str):
        raise ValueError('Email é obrigatório')
    try:
        validated = validate_email(email.strip(), check_deliverability=False)
        return validated.normalized
    except EmailNotValidError as e:
        raise ValueError(f'Email inválido: {str(e)}')


def validate_string(value, field_name: str, min_length: int = 1, required: bool = True) -> str:
    """Valida uma string com tamanho mínimo."""
    if not value or not isinstance(value, str):
        if required:
            raise ValueError(f'{field_name} é obrigatório')
        return ''
    value = value.strip()
    if len(value) < min_length:
        raise ValueError(f'{field_name} deve ter no mínimo {min_length} caracteres')
    return value


# ── Auth schemas (classes de validação) ──────────────────────────────────────

class LoginSchema:
    def __init__(self, email: str, password: str, **kwargs):
        self.email = validate_email_field(email)
        self.password = validate_string(password, 'Senha')


class RegisterSchema:
    def __init__(self, email: str, name: str, password: str, device_id: Optional[str] = "", **kwargs):
        self.email = validate_email_field(email)
        self.name = validate_string(name, 'Nome')
        self.password = validate_string(password, 'Senha', min_length=8)
        self.device_id = device_id or ""


class ForgotPasswordSchema:
    def __init__(self, email: str, **kwargs):
        self.email = validate_email_field(email)


class ResetPasswordSchema:
    def __init__(self, token: str, password: str, **kwargs):
        self.token = validate_string(token, 'Token')
        self.password = validate_string(password, 'Senha', min_length=8)


class UpdateNameSchema:
    def __init__(self, name: str, **kwargs):
        self.name = validate_string(name, 'Nome', min_length=1)


class UpdatePasswordSchema:
    def __init__(self, old_password: str, new_password: str, **kwargs):
        self.old_password = validate_string(old_password, 'Senha atual')
        self.new_password = validate_string(new_password, 'Nova senha', min_length=8)


class GoogleTokenSchema:
    def __init__(self, id_token: str, device_id: Optional[str] = "", **kwargs):
        self.id_token = validate_string(id_token, 'Token Google', min_length=10)
        self.device_id = device_id or ""


# ── Input validation helpers ──────────────────────────────────────────────────

def safe_float(value, default: float = 0.0, *, label: str = 'campo') -> float:
    """
    Converte value para float de forma segura.
    Retorna default se value for None ou string vazia.
    Levanta ValueError com mensagem clara se o valor for inválido.
    """
    if value is None or value == '':
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ValueError(f'Campo "{label}" deve ser numérico, recebido: {value!r}')


def safe_int(value, default: int = 0, *, label: str = 'campo') -> int:
    """
    Converte value para int de forma segura.
    Retorna default se value for None ou string vazia.
    Levanta ValueError com mensagem clara se o valor for inválido.
    """
    if value is None or value == '':
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f'Campo "{label}" deve ser um inteiro, recebido: {value!r}')


def parse_date(value: str, *, required: bool = False, label: str = 'date') -> str:
    """
    Valida que value é uma data no formato AAAA-MM-DD.
    Retorna a string normalizada ou '' se vazio e not required.
    Levanta ValueError se o formato for inválido ou se required e vazio.
    """
    if not value:
        if required:
            raise ValueError(f'Campo "{label}" é obrigatório (formato AAAA-MM-DD)')
        return ''
    s = str(value).strip()
    if not _DATE_RE.match(s):
        raise ValueError(
            f'Campo "{label}" inválido: esperado AAAA-MM-DD, recebido {value!r}'
        )
    return s
