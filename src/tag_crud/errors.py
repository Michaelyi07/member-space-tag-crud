"""Service-layer errors mapped to HTTP statuses at the app boundary."""
from __future__ import annotations


class AppError(Exception):
    status_code = 400

    def __init__(self, message: str, code: str = "error"):
        super().__init__(message)
        self.code = code


class NotFound(AppError):
    status_code = 404

    def __init__(self, message: str, code: str = "not_found"):
        super().__init__(message, code)


class Conflict(AppError):
    status_code = 409

    def __init__(self, message: str, code: str = "conflict"):
        super().__init__(message, code)


class Validation(AppError):
    status_code = 422

    def __init__(self, message: str, code: str = "validation"):
        super().__init__(message, code)
