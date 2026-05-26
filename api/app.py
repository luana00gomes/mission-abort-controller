"""API FastAPI do sistema de aborto.

Endpoints:
  GET  /events   — stream SSE com eventos em tempo real
  POST /start    — inicia missão (IDLE → RUNNING)
  POST /abort    — solicita e executa aborto (RUNNING → ABORTED)
  POST /recover  — retorna ao IDLE após aborto concluído
  GET  /status   — estado atual + métricas

Modo de criação:
  app = create_app()           # usa PLCMock + fakeredis (simulação)
  app = create_app(plc, store, publisher)  # injeção de dependências (testes)
"""

import asyncio
import json
import os
import queue
from typing import AsyncGenerator

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from sse_starlette.sse import EventSourceResponse
from loguru import logger

_FRONTEND_HTML = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "frontend", "index.html",
)

from config import SIMULATION_MODE, COIL_SYSTEM_OK, REDIS_HOST, REDIS_PORT, REDIS_DB
from interfaces.plc_mock import PLCMock
from services.redis_store import RedisStore
from services.sse_publisher import SSEPublisher
from core.abort_controller import AbortController


def create_app(
    plc=None,
    store: RedisStore | None = None,
    publisher: SSEPublisher | None = None,
) -> FastAPI:
    """Cria e configura a aplicação FastAPI com dependências injetáveis."""

    # --- Infraestrutura padrão (simulação) ---
    if plc is None:
        plc = PLCMock()
        plc.connect()
        plc.write_coil(COIL_SYSTEM_OK, True)

    if store is None:
        if SIMULATION_MODE:
            import fakeredis
            store = RedisStore(fakeredis.FakeRedis(decode_responses=True))
        else:
            import redis as redis_lib
            store = RedisStore(
                redis_lib.Redis(
                    host=REDIS_HOST, port=REDIS_PORT, db=REDIS_DB, decode_responses=True
                )
            )

    if publisher is None:
        publisher = SSEPublisher()

    controller = AbortController(plc, store, publisher)

    app = FastAPI(
        title="Abort System API",
        description="Controle de aborto seguro de missões — UFSC TCC Luana Gomes",
        version="1.0.0",
    )

    # ----------------------------------------------------------------
    # Frontend
    # ----------------------------------------------------------------

    @app.get("/", include_in_schema=False)
    async def frontend():
        return FileResponse(_FRONTEND_HTML)

    # ----------------------------------------------------------------
    # SSE
    # ----------------------------------------------------------------

    @app.get("/events", summary="Stream SSE de eventos do ciclo de aborto")
    async def events():
        """Conecta ao stream de eventos em tempo real.

        Eventos emitidos: state_changed, abort_requested, abort_started,
        abort_completed, abort_error, ping (keepalive).
        """
        q = publisher.subscribe()

        async def generator() -> AsyncGenerator:
            try:
                while True:
                    try:
                        event = await asyncio.to_thread(q.get, True, 1.0)
                        yield {
                            "event": event.get("type", "message"),
                            "data":  json.dumps(event, ensure_ascii=False),
                        }
                    except queue.Empty:
                        yield {"event": "ping", "data": ""}
            except asyncio.CancelledError:
                pass
            finally:
                publisher.unsubscribe(q)

        return EventSourceResponse(generator())

    # ----------------------------------------------------------------
    # Controle do ciclo
    # ----------------------------------------------------------------

    @app.post("/start", summary="Inicia novo ciclo de missão (IDLE → RUNNING)")
    async def start_cycle():
        if controller.state != "IDLE":
            raise HTTPException(
                status_code=400,
                detail=f"Não é possível iniciar: estado atual é '{controller.state}'",
            )
        abort_id = controller.new_cycle()
        ok = controller.start()
        if not ok:
            raise HTTPException(
                status_code=422,
                detail="Pré-condições não satisfeitas (sistemas não nominais)",
            )
        logger.info(f"[API] /start → abort_id={abort_id} state={controller.state}")
        return {"abort_id": abort_id, "state": controller.state}

    @app.post("/abort", summary="Solicita e executa aborto (RUNNING → ABORTED)")
    async def request_abort():
        if controller.state != "RUNNING":
            raise HTTPException(
                status_code=400,
                detail=f"Aborto inválido: estado atual é '{controller.state}'",
            )
        controller.request_abort()
        metrics = await asyncio.to_thread(controller.run_abort_cycle)
        logger.info(f"[API] /abort concluído abort_id={controller.abort_id} metrics={metrics}")
        return {
            "abort_id": controller.abort_id,
            "state":    controller.state,
            "metrics":  metrics,
        }

    @app.post("/recover", summary="Retorna ao IDLE após aborto concluído")
    async def recover():
        if controller.state != "ABORTED":
            raise HTTPException(
                status_code=400,
                detail=f"Recover inválido: estado atual é '{controller.state}'",
            )
        controller.recover()
        return {"state": controller.state}

    @app.get("/status", summary="Estado atual, abort_id e métricas")
    async def status():
        metrics = None
        if controller.abort_id:
            metrics = controller.store.get_metrics(controller.abort_id)
        return {
            "state":           controller.state,
            "abort_id":        controller.abort_id,
            "sse_subscribers": publisher.subscriber_count,
            "metrics":         metrics,
        }

    return app


# Instância padrão — usada pelo uvicorn: uvicorn api.app:app
app = create_app()
