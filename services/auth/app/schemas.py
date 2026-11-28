from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from budgetcommon.categories import AGE_BRACKETS, OCCUPATIONS, REGIONS

AgeBracket = Literal[tuple(AGE_BRACKETS)]  # type: ignore[valid-type]
Region = Literal[tuple(REGIONS)]  # type: ignore[valid-type]
Occupation = Literal[tuple(OCCUPATIONS)]  # type: ignore[valid-type]


class Profile(BaseModel):
    display_name: str | None = Field(None, max_length=100)
    age_bracket: AgeBracket | None = None
    occupation: Occupation | None = None
    region: Region | None = None
    household_size: int | None = Field(None, ge=1, le=12, description="People sharing the budget")


class RegisterRequest(Profile):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UserOut(Profile):
    model_config = ConfigDict(from_attributes=True)
    id: int
    email: str
    role: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut
