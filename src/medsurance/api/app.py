"""The HTTP endpoints. They add no clinical rule and no privacy rule of their own."""

import json
import logging
from collections.abc import Callable, Coroutine
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal, get_args

import duckdb
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from medsurance.ingestion.source import IngestionError
from medsurance.privacy.release import ReleasedCount, SuppressedCount
from medsurance.queries.models import (
    INGREDIENTS,
    OFFICIAL_PRESET,
    OFFICIAL_QUERY,
    CohortQuery,
    LabTiming,
    Operator,
    query_error,
)
from medsurance.queries.service import DatasetStatus, count_cohort, read_status
from medsurance.validation.catalog import DIABETES_CODE, LAB_UNITS

MAX_BODY_BYTES = 4096
HTTP_ERRORS = {
    400: ("INVALID_REQUEST", "The request cannot be read."),
    404: ("NOT_FOUND", "This address does not exist."),
    405: ("METHOD_NOT_ALLOWED", "This address does not support this method."),
    413: ("BODY_TOO_LARGE", f"The body can have {MAX_BODY_BYTES} bytes at most."),
}
INTERNAL_ERROR = ("INTERNAL_ERROR", "The request failed. Try again later.")


class ErrorDetail(BaseModel):
    """A fixed code and a fixed message."""

    code: str
    message: str


class ErrorAnswer(BaseModel):
    """The one form of every error."""

    error: ErrorDetail


class Health(BaseModel):
    """The API is ready to answer."""

    status: Literal["ready"] = "ready"


class LabTest(BaseModel):
    """One numeric lab test and its only supported unit."""

    code: str
    unit: str


class Catalog(BaseModel):
    """The reviewed terms. It holds no counts."""

    diagnosis_codes: list[str]
    medications: list[str]
    labs: list[LabTest]
    operators: list[str]
    lab_timings: list[str]
    presets: list[str]


def unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Refuse a repeated field. The normal reader keeps only the last value.

    Raises:
        json.JSONDecodeError: A field is there twice. FastAPI turns this into a 422.
    """
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise json.JSONDecodeError("Repeated field", "", 0)
    return fields


class ExactRequest(Request):
    """A request that keeps each field and each decimal number as it was sent."""

    async def json(self) -> Any:  # noqa: ANN401
        """Read 5.70000000000000000001 as it is. The normal reader gives 5.7."""
        return json.loads(
            await self.body(), parse_float=Decimal, object_pairs_hook=unique_fields
        )


class ExactRoute(APIRoute):
    """A route that reads its body with ExactRequest."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        """Return the normal handler, with the exact reader in front of it."""
        handler = super().get_route_handler()

        async def handle(request: Request) -> Response:
            return await handler(ExactRequest(request.scope, request.receive))

        return handle


def error_response(status: int, code: str, message: str) -> JSONResponse:
    """Return one error in the common form."""
    answer = ErrorAnswer(error=ErrorDetail(code=code, message=message))
    return JSONResponse(answer.model_dump(), status)


def create_app(workspace: Path) -> FastAPI:
    """Return the API for one workspace. No request can choose another one."""
    app = FastAPI(
        title="Medsurance",
        description="Cohort counts with privacy checks. Synthetic data only.",
        # The normal documentation pages load scripts from the internet.
        docs_url=None,
        redoc_url=None,
        max_body_size=MAX_BODY_BYTES,
        responses={
            422: {"model": ErrorAnswer, "description": "The query is not allowed"},
            503: {"model": ErrorAnswer, "description": "No dataset is available"},
        },
    )
    app.router.route_class = ExactRoute
    # A website can point its own host name at 127.0.0.1. This check stops it.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.exception_handler(RequestValidationError)
    def refuse_query(_: Request, error: RequestValidationError) -> JSONResponse:
        safe = query_error(error.errors())
        return error_response(422, safe.code, str(safe))

    @app.exception_handler(HTTPException)
    def refuse_request(_: Request, error: HTTPException) -> JSONResponse:
        return error_response(
            error.status_code, *HTTP_ERRORS.get(error.status_code, INTERNAL_ERROR)
        )

    @app.exception_handler(IngestionError)
    def report_no_dataset(_: Request, error: IngestionError) -> JSONResponse:
        return error_response(503, error.code, str(error))

    @app.exception_handler(duckdb.Error)
    @app.exception_handler(OSError)
    def hide_failure(_: Request, error: Exception) -> JSONResponse:
        # The original message can hold a path or a value, so keep only its type.
        logging.getLogger("uvicorn.error").error("Failed: %s", type(error).__name__)
        return error_response(500, *INTERNAL_ERROR)

    @app.get("/health")
    def health() -> Health:
        """Tell if there is a dataset to answer from."""
        read_status(workspace)
        return Health()

    @app.get("/api/v1/catalog")
    def catalog() -> Catalog:
        """List the terms that a query can use."""
        return Catalog(
            diagnosis_codes=[DIABETES_CODE],
            medications=sorted(INGREDIENTS),
            labs=[LabTest(code=code, unit=unit) for code, unit in LAB_UNITS.items()],
            operators=list(get_args(Operator.__value__)),
            lab_timings=list(get_args(LabTiming.__value__)),
            presets=[OFFICIAL_PRESET],
        )

    @app.get("/api/v1/datasets/status")
    def dataset_status() -> DatasetStatus:
        """Describe the active dataset, without totals."""
        return read_status(workspace)

    @app.post("/api/v1/cohorts/query")
    def query_cohort(query: CohortQuery) -> ReleasedCount | SuppressedCount:
        """Count the patients who match all given filters."""
        return count_cohort(workspace, query)

    @app.get(f"/api/v1/cohorts/presets/{OFFICIAL_PRESET}")
    def query_preset() -> ReleasedCount | SuppressedCount:
        """Answer the official research question with the general query."""
        return count_cohort(workspace, OFFICIAL_QUERY)

    return app
