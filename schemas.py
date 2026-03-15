from pydantic import BaseModel, EmailStr, Field
from typing import Optional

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
