"""Local HTTP service. Run with ``python -m evidence_desk.api``; it binds to loopback only."""

from __future__ import annotations

import argparse
import json
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from evidence_desk.config import ROOT
from evidence_desk.security import QueryError, injection_flags
from evidence_desk.service import Service

MAX_BODY_BYTES = 8192
HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; base-uri 'none'; "
    "frame-ancestors 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}
logger = logging.getLogger("evidence_desk")


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    question: str = Field(max_length=4000)
    version: str = Field(max_length=10)
    retrieval_mode: str | None = Field(default=None, max_length=20)
    generation_mode: str | None = Field(default=None, max_length=20)


def error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def benchmark_results() -> dict:
    reports = ROOT / "reports"
    output = {}
    for name, path in {
        "retrieval_dev": reports / "retrieval_dev.json",
        "retrieval_test": reports / "retrieval_test.json",
        "answers_extractive": reports / "answers" / "final2_extractive_summary.json",
        "answers_llm": reports / "answers" / "final2_llm_summary.json",
        "security": reports / "security_llm.json",
    }.items():
        if path.is_file():
            output[name] = json.loads(path.read_text(encoding="utf-8"))
    return output


def create_app(service: Service | None = None) -> FastAPI:
    state: dict[str, Service] = {}
    if service is not None:
        state["service"] = service

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        if "service" not in state:
            state["service"] = Service.from_disk()
        yield

    app = FastAPI(
        title="Evidence Desk", version="0.1.0", lifespan=lifespan, docs_url=None, redoc_url=None
    )
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"]
    )

    @app.middleware("http")
    async def limits_and_headers(request: Request, call_next):
        if request.method == "POST" and len(await request.body()) > MAX_BODY_BYTES:
            return error(413, "too_large", "Request body is too large.")
        response = await call_next(request)
        response.headers.update(HEADERS)
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_: Request, exc: RequestValidationError):
        fields = sorted({str(e["loc"][-1]) for e in exc.errors()})
        return error(422, "invalid_request", f"Invalid or missing field(s): {', '.join(fields)}.")

    @app.get("/api/health")
    def health() -> dict:
        svc = state["service"]
        llm = svc.llm_status()
        model = {"name": llm["model"], "digest": llm["digest"]} if llm["available"] else None
        return {
            "status": "ok",
            "versions": {
                v: {
                    "chunks": i.meta["chunks"],
                    "documents": i.meta["documents"],
                    "fingerprint": i.meta["corpus_fingerprint"],
                }
                for v, i in svc.retriever.indexes.items()
            },
            "retrieval_modes": svc.capabilities()["modes"],
            "capabilities": svc.capabilities(),
            "default_retrieval_mode": svc.settings["retrieval"]["mode"],
            "local_model": model,
            "llm": {k: llm[k] for k in ("available", "model", "reason")},
            "premise_checks": svc.settings.get("checks", {}).get("premises", True),
            "min_rerank": svc.thresholds.min_rerank,
        }

    @app.post("/api/ask")
    def ask(body: AskRequest):
        mode = body.generation_mode or state["service"].settings["generation"]["mode"]
        if mode == "llm" and not state["service"].llm_status()["available"]:
            return error(
                503,
                "model_unavailable",
                "The optional local language model is not available. "
                "Quoted answers do not need it.",
            )
        try:
            return state["service"].answer(
                body.question,
                body.version,
                retrieval_mode=body.retrieval_mode,
                generation_mode=body.generation_mode,
            )
        except QueryError as exc:
            return error(400, exc.code, str(exc))
        except ValueError as exc:
            return error(400, "invalid_option", str(exc))
        except Exception:
            logger.exception("request failed")
            return error(500, "internal_error", "The request could not be completed.")

    @app.get("/api/source/{version}/{chunk_id}")
    def source(version: str, chunk_id: str):
        index = state["service"].retriever.indexes.get(version)
        chunk = next((c for c in index.chunks if c.chunk_id == chunk_id), None) if index else None
        if chunk is None:
            return error(404, "unknown_source", "No passage has that identifier in this version.")
        return {**chunk.to_dict(), "injection_flags": injection_flags(chunk.content)}

    @app.get("/api/benchmark")
    def benchmark() -> dict:
        return benchmark_results()

    app.mount("/", StaticFiles(directory=ROOT / "site", html=True), name="site")
    return app


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    uvicorn.run(create_app(), host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
