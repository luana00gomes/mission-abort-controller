"""Benchmark automatizado: 1000 ciclos de aborto com métricas e gráficos.

Executa 1000 ciclos com latência aleatória do CLP (1–20 ms) e tempo de
missão aleatório (50–1500 ms), coleta as métricas e gera benchmark_results.png.
A interface em http://localhost:8000 mostra o progresso em tempo real via SSE.

Uso:
    cd abort_system
    pip install matplotlib numpy
    python benchmark.py
"""

import random
import sys
import threading
import time

import fakeredis
import matplotlib
import matplotlib.pyplot as plt
import numpy as np
import uvicorn
from loguru import logger

from api.app import create_app
from config import COIL_SYSTEM_OK
from core.abort_controller import AbortController
from interfaces.plc_mock import PLCMock
from services.redis_store import RedisStore
from services.sse_publisher import SSEPublisher

matplotlib.use("Agg")

TOTAL_CYCLES = 1000
MISSION_MIN_S = 0.05
MISSION_MAX_S = 1.5
PLC_LATENCY_MIN_MS = 1
PLC_LATENCY_MAX_MS = 20
OUTPUT_FILE = "benchmark_results.png"
RANDOM_SEED = 42


# ---------------------------------------------------------------------------
# Loop de benchmark
# ---------------------------------------------------------------------------

def run_benchmark(
    controller: AbortController,
    plc: PLCMock,
    publisher: SSEPublisher,
) -> list[dict]:
    random.seed(RANDOM_SEED)
    results: list[dict] = []

    publisher.publish({"type": "benchmark_started", "total": TOTAL_CYCLES})
    logger.info(f"Iniciando benchmark: {TOTAL_CYCLES} ciclos")

    for i in range(1, TOTAL_CYCLES + 1):
        latency_ms = random.uniform(PLC_LATENCY_MIN_MS, PLC_LATENCY_MAX_MS)
        mission_s  = random.uniform(MISSION_MIN_S, MISSION_MAX_S)

        plc._latency_s = latency_ms / 1000.0

        controller.new_cycle()
        controller.start()
        time.sleep(mission_s)
        controller.request_abort()
        metrics = controller.run_abort_cycle()
        controller.recover()

        results.append({
            "cycle":      i,
            "latency_ms": latency_ms,
            "mission_ms": mission_s * 1000,
            **metrics,
        })

        publisher.publish({
            "type":    "benchmark_progress",
            "current": i,
            "total":   TOTAL_CYCLES,
            "metrics": metrics,
        })

        if i % 100 == 0:
            avg = np.mean([r["t_reaction_ms"] for r in results[-100:]])
            logger.info(
                f"  {i:>4}/{TOTAL_CYCLES}  avg t_reaction (últimas 100) = {avg:.3f} ms"
            )

    publisher.publish({"type": "benchmark_completed", "total": TOTAL_CYCLES})
    logger.info("Benchmark concluído.")
    return results


# ---------------------------------------------------------------------------
# Geração de gráficos
# ---------------------------------------------------------------------------

def _moving_average(data: np.ndarray, window: int) -> np.ndarray:
    return np.convolve(data, np.ones(window) / window, mode="valid")


def generate_charts(results: list[dict]) -> None:
    reaction   = np.array([r["t_reaction_ms"]    for r in results])
    mitigation = np.array([r["t_mitigation_ms"]  for r in results])
    total      = np.array([r["t_abort_total_ms"] for r in results])
    cycles     = np.arange(1, TOTAL_CYCLES + 1)

    fig, axes = plt.subplots(2, 2, figsize=(14, 10))
    fig.suptitle(
        f"Benchmark de Aborto de Missão — {TOTAL_CYCLES} ciclos",
        fontsize=14, fontweight="bold",
    )

    bins = 50
    ax = axes[0, 0]
    ax.hist(reaction,   bins=bins, alpha=0.65, label="t_reaction_ms",    color="#e74c3c")
    ax.hist(mitigation, bins=bins, alpha=0.65, label="t_mitigation_ms",  color="#3498db")
    ax.hist(total,      bins=bins, alpha=0.65, label="t_abort_total_ms", color="#2ecc71")
    ax.set_title("Distribuição das Métricas")
    ax.set_xlabel("Tempo (ms)"); ax.set_ylabel("Frequência")
    ax.legend(); ax.grid(axis="y", alpha=0.3)

    ax = axes[0, 1]
    bp = ax.boxplot(
        [reaction, mitigation, total],
        labels=["t_reaction", "t_mitigation", "t_abort_total"],
        patch_artist=True,
        medianprops={"color": "black", "linewidth": 2},
    )
    for patch, color in zip(bp["boxes"], ["#e74c3c", "#3498db", "#2ecc71"]):
        patch.set_facecolor(color); patch.set_alpha(0.7)
    ax.set_title("Box Plot Comparativo")
    ax.set_ylabel("Tempo (ms)"); ax.grid(axis="y", alpha=0.3)

    ax = axes[1, 0]
    window = 50
    x_ma = cycles[window - 1:]
    ax.plot(x_ma, _moving_average(reaction,   window), color="#e74c3c", linewidth=1.5, label="t_reaction_ms")
    ax.plot(x_ma, _moving_average(mitigation, window), color="#3498db", linewidth=1.5, label="t_mitigation_ms")
    ax.plot(x_ma, _moving_average(total,      window), color="#2ecc71", linewidth=1.5, label="t_abort_total_ms")
    ax.set_title(f"Evolução Temporal (média móvel {window})")
    ax.set_xlabel("Ciclo"); ax.set_ylabel("Tempo (ms)")
    ax.legend(); ax.grid(alpha=0.3)

    ax = axes[1, 1]
    sc = ax.scatter(reaction, total, c=mitigation, cmap="plasma", alpha=0.4, s=8)
    fig.colorbar(sc, ax=ax).set_label("t_mitigation_ms")
    ax.set_title("Reação × Total (cor = mitigação)")
    ax.set_xlabel("t_reaction_ms"); ax.set_ylabel("t_abort_total_ms")
    ax.grid(alpha=0.3)

    plt.tight_layout()
    fig.savefig(OUTPUT_FILE, dpi=150, bbox_inches="tight")
    logger.info(f"Gráfico salvo em: {OUTPUT_FILE}")

    print("\n  ┌──────────────────────────────────────────────────────────┐")
    print("  │              ESTATÍSTICAS — 1000 CICLOS                  │")
    print("  ├────────────────────┬────────────┬────────────┬───────────┤")
    print("  │ Métrica            │    Média   │   Mediana  │   P95     │")
    print("  ├────────────────────┼────────────┼────────────┼───────────┤")
    for label, data in [
        ("t_reaction_ms   ", reaction),
        ("t_mitigation_ms ", mitigation),
        ("t_abort_total_ms", total),
    ]:
        print(
            f"  │ {label} │ {np.mean(data):>9.3f}  │"
            f" {np.median(data):>9.3f}  │ {np.percentile(data, 95):>8.3f}  │"
        )
    print("  └────────────────────┴────────────┴────────────┴───────────┘\n")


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
    store        = RedisStore(redis_client)
    publisher    = SSEPublisher()
    controller   = AbortController(plc, store, publisher)

    app = create_app(plc=plc, store=store, publisher=publisher)
    cfg = uvicorn.Config(app, host="0.0.0.0", port=8000, log_level="warning")
    srv = uvicorn.Server(cfg)
    threading.Thread(target=srv.run, daemon=True).start()
    time.sleep(0.8)
    logger.info("Interface disponível em http://localhost:8000")

    t0 = time.perf_counter()
    results = run_benchmark(controller, plc, publisher)
    elapsed = time.perf_counter() - t0
    logger.info(f"Tempo total de execução: {elapsed:.1f} s")

    generate_charts(results)

    logger.info("Servidor ativo. Ctrl+C para encerrar.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        srv.should_exit = True


if __name__ == "__main__":
    main()
