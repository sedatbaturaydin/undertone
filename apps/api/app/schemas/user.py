from pydantic import BaseModel


class User(BaseModel):
    """Token'dan türetilen kimliği doğrulanmış kullanıcı."""

    id: str
    email: str | None = None
