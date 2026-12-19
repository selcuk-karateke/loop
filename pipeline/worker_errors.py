"""HTTP-like errors raised by step workers.

Subclass of FastAPI's HTTPException so a route that calls a shared helper
still returns the same status and detail. job_runtime duck-types
status_code / detail and does not import FastAPI.
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException


class WorkerHttpError(HTTPException):
    def __init__(self, status_code: int, detail: Any = None) -> None:
        super().__init__(status_code=status_code, detail=detail)
