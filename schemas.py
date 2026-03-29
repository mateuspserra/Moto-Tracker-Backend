from pydantic import BaseModel, EmailStr, Field
from typing import Optional
import re as _re

_DATE_RE = _re.compile(r'^\d{4}-\d{2}-\d{2}$')


# ── Auth schemas ──────────────────────────────────────────────────────────────

class LoginSchema(BaseModel):
    email: EmailStr
    password: str

class RegisterSchema(BaseModel):
    email: EmailStr
    name: str
    password: str = Field(min_length=6)
    device_id: Optional[str] = ""

class ForgotPasswordSchema(BaseModel):
    email: EmailStr

class ResetPasswordSchema(BaseModel):
    token: str
    password: str = Field(min_length=6)

class UpdateNameSchema(BaseModel):
    name: str = Field(min_length=1)

class UpdatePasswordSchema(BaseModel):
    old_password: str
    new_password: str = Field(min_length=6)

class GoogleTokenSchema(BaseModel):
    id_token: str = Field(min_length=10)
    device_id: Optional[str] = ""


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
