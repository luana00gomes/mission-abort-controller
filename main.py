"""Ponto de entrada — simulação completa do ciclo de aborto.

Executa:
  1. Inicia API FastAPI em thread separada (porta 8000)
  2. Roda cenário nominal: start → missão → abort → recover
  3. Imprime métricas e mantém servidor ativo até Ctrl+C

Uso:
    cd abort_system
    python main.py
"""

import sys
import time
import threading

import fakeredis
import uvicorn
from loguru import logger

from config import COIL_SYSTEM_OK
from interfaces.plc_mock import PLCMock
from services.redis_store import RedisStore
from services.sse_publisher import SSEPublisher
from core.abort_controller import AbortController
from api.app import create_app


# ---------------------------------------------------------------------------
# Cenário de simulação
# ---------------------------------------------------------------------------

def run_simulation(controller: AbortController) -> None:
    logger.info("=" * 60)
    logger.info("SIMULAÇÃO — início do ciclo de missão")
    logger.info("=" * 60)

    # 1. Prepara novo ciclo
    abort_id = controller.new_cycle()
    logger.info(f"Novo ciclo: abort_id={abort_id}")

    # 2. Inicia missão
    ok = controller.start()
    if not ok:
        logger.error("FALHA: sistemas não nominais, missão não iniciada")
        return
    logger.info(f"Estado: {controller.state}")

    # 3. Missão em execução por 1 segundo
    logger.info("Missão em execução... (1s)")
    time.sleep(1.0)

    # 4. Solicita aborto
    logger.info(">> Solicitando aborto...")
    controller.request_abort()
    logger.info(f"Estado: {controller.state}")

    # 5. Executa ciclo completo de aborto
    metrics = controller.run_abort_cycle()
    logger.info(f"Estado final: {controller.state}")

    # 6. Exibe métricas
    logger.info("-" * 40)
    logger.info("MÉTRICAS DO CICLO:")
    logger.info(f"  t_reaction_ms    = {metrics['t_reaction_ms']:.3f} ms")
    logger.info(f"  t_mitigation_ms  = {metrics['t_mitigation_ms']:.3f} ms")
    logger.info(f"  t_abort_total_ms = {metrics['t_abort_total_ms']:.3f} ms")
    logger.info("-" * 40)

    # 7. Recover → IDLE
    controller.recover()
    logger.info(f"Estado após recover: {controller.state}")
    logger.info("=" * 60)
    logger.info("SIMULAÇÃO CONCLUÍDA COM SUCESSO")
    logger.info("=" * 60)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    # Configura logging
    logger.remove()
    logger.add(
        sys.stdout,
        format="<green>{time:HH:mm:ss.SSS}</green> | <level>{level:<8}</level> | {message}",
        level="DEBUG",
        colorize=True,
    )
    logger.add(
        "abort_system.log",
        rotation="10 MB",
        retention="7 days",
        level="DEBUG",
    )

    # Infraestrutura
    plc = PLCMock(latency_ms=5)
    plc.connect()
    plc.write_coil(COIL_SYSTEM_OK, True)

    redis_client = fakeredis.FakeRedis(decode_responses=True)
    store        = RedisStore(redis_client)
    publisher    = SSEPublisher()
    controller   = AbortController(plc, store, publisher)

    # Inicia servidor FastAPI em thread daemon
    app    = create_app(plc=plc, store=store, publisher=publisher)
    config = uvicorn.Config(app, host="0.0.0.0", port=8000, log_level="warning")
    server = uvicorn.Server(config)
    api_thread = threading.Thread(target=server.run, daemon=True)
    api_thread.start()
    time.sleep(0.6)  # aguarda a API subir
    logger.info("API disponível em http://localhost:8000")
    logger.info("  Docs: http://localhost:8000/docs")
    logger.info("  SSE:  curl -N http://localhost:8000/events")

    # Executa simulação
    run_simulation(controller)

    logger.info("Servidor ativo. Ctrl+C para encerrar.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        logger.info("Encerrando servidor...")
        server.should_exit = True
        api_thread.join(timeout=3)


if __name__ == "__main__":
    main()
