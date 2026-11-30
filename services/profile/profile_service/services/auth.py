from __future__ import annotations

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from profile_service.errors import DuplicateEmailError, InvalidCredentialsError
from profile_service.repositories import UserRepository
from profile_service.schemas import TokenResponse, UserOut
from profile_service.security import PasswordService, TokenService


class AuthService:
    def __init__(self, session: Session, passwords: PasswordService, tokens: TokenService) -> None:
        self.session = session
        self.users = UserRepository(session)
        self.passwords = passwords
        self.tokens = tokens

    def signup(self, email: str, password: str) -> TokenResponse:
        if self.users.get_by_email(email) is not None:
            raise DuplicateEmailError()
        try:
            user = self.users.add(email, self.passwords.hash(password))
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise DuplicateEmailError() from exc
        return self._response(user.id, user.email)

    def login(self, email: str, password: str) -> TokenResponse:
        user = self.users.get_by_email(email)
        if user is None:
            self.passwords.verify_dummy(password)
            raise InvalidCredentialsError()
        if not self.passwords.verify(password, user.password_hash):
            raise InvalidCredentialsError()
        return self._response(user.id, user.email)

    def _response(self, user_id: str, email: str) -> TokenResponse:
        return TokenResponse(
            access_token=self.tokens.issue(user_id), user=UserOut(user_id=user_id, email=email)
        )
