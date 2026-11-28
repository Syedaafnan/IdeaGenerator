"""Domain errors. The API layer turns them into HTTP responses."""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    status_code = 400

    def __init__(self, detail: Any = None) -> None:
        self.detail = detail if detail is not None else self.__class__.__name__
        super().__init__(str(self.detail))


class DuplicateEmailError(AppError):
    status_code = 409

    def __init__(self) -> None:
        super().__init__("email already registered")


class InvalidCredentialsError(AppError):
    status_code = 401

    def __init__(self) -> None:
        super().__init__("invalid email or password")


class InvalidTokenError(AppError):
    status_code = 401

    def __init__(self) -> None:
        super().__init__("invalid or expired token")


class NotFoundError(AppError):
    status_code = 404


class ConflictError(AppError):
    status_code = 409


class InvalidInputError(AppError):
    status_code = 422


class CacheUnavailableError(AppError):
    status_code = 503

    def __init__(self) -> None:
        super().__init__("cache backend unavailable")
