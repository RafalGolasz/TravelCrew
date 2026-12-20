"""API TravelCrew AI — dwustopniowe planowanie z kontrolą brakujących danych."""
from contextlib import asynccontextmanager
import logging
import os

from dotenv import load_dotenv
load_dotenv()  # ładuje backend/.env przy uruchomieniu z katalogu backend

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
import psycopg

from .graph import CoordinatorFormatError, graph, planner_graph
from .schemas import PlanRequest, PlanResponse, TravelRequirements, find_missing
from . import search_store
from .accounts import router as accounts_router, trusted_web_origins
from .flights import router as flights_router
from .ground import router as ground_router
from .profiles import router as profile_router
from .comparisons import router as comparisons_router
from .trips import SelectedOffers, resolve_offers, router as trips_router
from .providers.serpapi import Usage, usage
from uuid import UUID, uuid4

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        yield
    finally:
        await search_store.close()


app = FastAPI(title="TravelCrew AI API", version="0.4.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=trusted_web_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "X-TravelCrew-Legacy", "X-TravelCrew-Workflow"],
    expose_headers=["X-SerpApi-Requests", "X-SerpApi-Cache-Hits"],
)


class ProviderRequestsHeader:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        raw = dict(scope.get("headers", [])).get(b"x-travelcrew-workflow", b"")
        try:
            workflow = UUID(raw.decode("ascii")).hex
        except (ValueError, UnicodeError):
            workflow = uuid4().hex
        meter = Usage(workflow)
        token = usage.set(meter)

        async def send_count(message):
            if message["type"] == "http.response.start":
                message = {**message, "headers": [
                    *message.get("headers", []), (b"x-serpapi-requests", str(meter.calls).encode()),
                    (b"x-serpapi-cache-hits", str(meter.cached).encode()),
                ]}
            await send(message)

        try:
            await self.app(scope, receive, send_count)
        finally:
            usage.reset(token)


app.add_middleware(ProviderRequestsHeader)
app.include_router(flights_router)
app.include_router(ground_router)
app.include_router(trips_router)
app.include_router(profile_router)
app.include_router(accounts_router)
app.include_router(comparisons_router)


@app.exception_handler(RequestValidationError)
async def safe_validation_errors(request: Request, exc: RequestValidationError):
    # Echo field names and validation messages, never credential input.
    detail = [{key: error[key] for key in ("loc", "msg", "type")} for error in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": detail})


@app.middleware("http")
async def private_responses(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith(("/api/auth", "/api/profile", "/api/trips")):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/health")
def health():
    return {"status": "ok", "app": "TravelCrew AI"}


@app.get("/api/health/db")
def health_db():
    try:
        with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=4) as connection:
            with connection.cursor() as cur:
                cur.execute("SELECT postgis_version()")
                version = cur.fetchone()[0]
        return {"status": "ok", "postgis_version": version}
    except Exception as exc:
        logger.exception("Problem z bazą danych")
        raise HTTPException(status_code=503, detail="Baza danych jest niedostępna.") from exc


@app.get("/api/health/redis")
async def health_redis():
    return await search_store.health()


@app.post("/api/plan", response_model=PlanResponse)
async def plan_trip(request: PlanRequest):
    """Wyciąga wymagania. Przy brakach wraca z potrzebnymi polami, bez planowania."""
    try:
        state = await graph.ainvoke({"prompt": request.prompt})
        requirements = TravelRequirements.model_validate(state["requirements"])
        missing = find_missing(requirements)
        return PlanResponse(
            status="needs_input" if missing else "ready",
            requirements=requirements,
            missing_fields=missing,
            plan=state.get("plan"),
        )
    except CoordinatorFormatError as exc:
        logger.warning("Coordinator zwrócił niepoprawną strukturę: %s", exc)
        raise HTTPException(status_code=502, detail="AI nie zwróciło poprawnego JSON. Spróbuj ponownie.") from exc
    except Exception as exc:
        logger.exception("Nie udało się wykonać workflow agentów")
        raise HTTPException(status_code=502, detail="Błąd usługi AI. Sprawdź logi backendu.") from exc


@app.post("/api/plan/complete", response_model=PlanResponse)
async def complete_trip(request: SelectedOffers):
    """Planner ze zwalidowanych danych formularza. Bez ponownego wywołania Coordinatora."""
    requirements = TravelRequirements.model_validate(request.model_dump())
    missing = find_missing(requirements)
    if missing:
        return PlanResponse(status="needs_input", requirements=requirements, missing_fields=missing)

    selected = await resolve_offers(request)
    quotes = [{key: entry["quote"].get(key) for key in ("kind", "seller", "title", "city", "price", "currency", "fetched_at", "source")}
              for entry in selected]
    try:
        state = await planner_graph.ainvoke({
            "requirements": requirements.model_dump(mode="json"), "offers": quotes,
        })
        return PlanResponse(status="ready", requirements=requirements, plan=state["plan"])
    except Exception as exc:
        logger.exception("Nie udało się wygenerować planu")
        raise HTTPException(status_code=502, detail="Błąd Planner Agent. Sprawdź logi backendu.") from exc
