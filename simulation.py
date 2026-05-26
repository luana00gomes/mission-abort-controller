"""Simulação interativa de missão com aborto via teclado.

Pressione "a" a qualquer momento durante a missão para disparar o ciclo
de aborto. A missão consiste em 50 waypoints de 0,2 s cada (~10 s total).

Uso:
    cd abort_system
    python simulation.py
"""

import select
import sys
import termios
import threading
import time
import tty

import fakeredis
import uvicorn
from loguru import logger

from api.app import create_app
from config import COIL_SYSTEM_OK
from core.abort_controller import AbortController
from interfaces.plc_mock import PLCMock
from services.redis_store import RedisStore
from services.sse_publisher import SSEPublisher

TOTAL_WAYPOINTS = 50
WAYPOINT_DURATION_S = 0.2


# ---------------------------------------------------------------------------
# Leitura de teclado sem Enter (modo raw)
# ---------------------------------------------------------------------------

def _keyboard_listener(abort_event: threading.Event, stop_event: threading.Event) -> None:
    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        while not stop_event.is_set():
            ready, _, _ = select.select([sys.stdin], [], [], 0.05)
            if ready:
                ch = sys.stdin.read(1)
                if ch.lower() == "a":
                    abort_event.set()
                    break
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)


# ---------------------------------------------------------------------------
# Barra de progresso inline
# ---------------------------------------------------------------------------

def _render_bar(current: int, total: int, width: int = 40) -> str:
    filled = int(width * current / total)
    bar = "#" * filled + "-" * (width - filled)
    pct = 100 * current / total
    return f"[{bar}] {current:>3}/{total}  {pct:5.1f}%"


# ---------------------------------------------------------------------------
# Loop de missão
# ---------------------------------------------------------------------------

def run_mission(controller: AbortController) -> dict | None:
    """Executa a missão e retorna métricas se abortada, None se concluída."""
    abort_event = threading.Event()
    stop_event = threading.Event()

    listener = threading.Thread(
        target=_keyboard_listener,
        args=(abort_event, stop_event),
        daemon=True,
    )
    listener.start()

    metrics = None
    aborted = False

    print("\n  Missão iniciada. Pressione [a] para abortar.\n")

    for wp in range(1, TOTAL_WAYPOINTS + 1):
        if abort_event.is_set():
            aborted = True
            break

        bar = _render_bar(wp, TOTAL_WAYPOINTS)
        print(f"\r  Waypoint {bar}", end="", flush=True)

        controller.publisher.publish({
            "type":             "waypoint_progress",
            "abort_id":         controller.abort_id,
            "waypoint_current": wp,
            "waypoint_total":   TOTAL_WAYPOINTS,
            "state":            controller.state,
        })

        time.sleep(WAYPOINT_DURATION_S)

    stop_event.set()
    listener.join(timeout=1.0)

    if aborted:
        print(f"\n\n  [ABORTO] Tecla 'a' detectada — iniciando ciclo de aborto...\n")
        controller.request_abort()
        metrics = controller.run_abort_cycle()
    else:
        print(f"\n\n  [CONCLUIDO] Todos os {TOTAL_WAYPOINTS} waypoints processados.\n")

    return metrics


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    logger.remove()
    logger.add(
        sys.stdout,
        format="<green>{time:HH:mm:ss.SSS}</green> | <level>{level:<8}</level> | {message}",
        level="INFO",
        colorize=True,
    )

    plc = PLCMock(latency_ms=5)
    plc.connect()
    plc.write_coil(COIL_SYSTEM_OK, True)

    redis_client = fakeredis.FakeRedis(decode_responses=True)
    store = RedisStore(redis_client)
    publisher = SSEPublisher()
    controller = AbortController(plc, store, publisher)

    app = create_app(plc=plc, store=store, publisher=publisher)
    cfg = uvicorn.Config(app, host="0.0.0.0", port=8000, log_level="warning")
    srv = uvicorn.Server(cfg)
    threading.Thread(target=srv.run, daemon=True).start()
    time.sleep(0.8)
    logger.info("Interface disponível em http://localhost:8000")

    abort_id = controller.new_cycle()
    logger.info(f"Ciclo iniciado: abort_id={abort_id}")

    ok = controller.start()
    if not ok:
        logger.error("Sistemas não nominais — missão não iniciada.")
        return

    metrics = run_mission(controller)

    if metrics:
        print("  ┌─────────────────────────────────────┐")
        print("  │         MÉTRICAS DE ABORTO           │")
        print("  ├─────────────────────────────────────┤")
        print(f"  │  t_reaction_ms    = {metrics['t_reaction_ms']:>10.3f} ms  │")
        print(f"  │  t_mitigation_ms  = {metrics['t_mitigation_ms']:>10.3f} ms  │")
        print(f"  │  t_abort_total_ms = {metrics['t_abort_total_ms']:>10.3f} ms  │")
        print("  └─────────────────────────────────────┘\n")

    controller.recover()
    logger.info(f"Sistema retornou ao estado: {controller.state}")


if __name__ == "__main__":
    main()
