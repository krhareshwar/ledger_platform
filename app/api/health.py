import logging
import secrets

from fastapi import APIRouter, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.api.dependencies import SessionDep
from app.core import metrics
from app.core.config import get_settings
from app.core.exceptions import AuthenticationError
from app.db.session import get_engine, ping_database
from app.schemas.common import HealthResponse, ReadinessResponse

logger = logging.getLogger(__name__)
router = APIRouter(tags=["operations"])


async def _database_is_up(session: SessionDep) -> bool:
    try:
        await ping_database(session)
    except Exception:  # details go to the log, never to the client
        logger.exception("database_health_check_failed")
        return False
    return True


@router.get("/health/live")
async def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health", response_model=HealthResponse)
async def health(session: SessionDep, response: Response) -> HealthResponse:
    up = await _database_is_up(session)
    response.status_code = 200 if up else 503
    return HealthResponse(
        status="ok" if up else "degraded", database="up" if up else "down"
    )


@router.get("/health/ready", response_model=ReadinessResponse)
async def ready(
    request: Request, session: SessionDep, response: Response
) -> ReadinessResponse:
    database_up = await _database_is_up(session)
    try:
        await request.app.state.rate_limiter.ping()
        limiter_up = True
    except Exception:
        logger.exception("rate_limiter_health_check_failed")
        limiter_up = False
    healthy = database_up and limiter_up
    response.status_code = 200 if healthy else 503
    return ReadinessResponse(
        status="ok" if healthy else "degraded",
        database="up" if database_up else "down",
        rate_limiter="up" if limiter_up else "down",
    )


@router.get("/metrics", include_in_schema=False)
async def prometheus_metrics(request: Request) -> Response:
    token = get_settings().metrics_token
    if token and token.get_secret_value():
        expected = f"Bearer {token.get_secret_value()}".encode()
        given = request.headers.get("authorization", "").encode()
        if not secrets.compare_digest(given, expected):
            raise AuthenticationError
    metrics.DB_CONNECTIONS_IN_USE.set(get_engine().pool.checkedout())
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
