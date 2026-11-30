from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from profile_service.models import User


class UserRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, email: str, password_hash: str) -> User:
        user = User(email=email, password_hash=password_hash)
        self.session.add(user)
        self.session.flush()
        return user

    def get(self, user_id: str) -> User | None:
        return self.session.get(User, user_id)

    def get_by_email(self, email: str) -> User | None:
        return self.session.scalar(select(User).where(User.email == email))
