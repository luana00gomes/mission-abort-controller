"""Orquestrador do ciclo de aborto seguro de missão.

AbortController serve como *model* da máquina de estados (transitions).
Cada método on_enter_<ESTADO> executa as ações correspondentes:
  - escreve sinais no CLP
  - atualiza estado no Redis
  - publica evento SSE
  - registra métricas de tempo
"""

import time
import uuid

from loguru import logger
from transitions import Machine
from transitions.core import MachineError

from config import (
    COIL_SYSTEM_OK,
    COIL_ABORT_REQUEST,
    COIL_ABORT_ACTIVE,
    COIL_ACTUATOR_STOP,
    COIL_TOOL_RETRACT,
    COIL_RESET_DONE,
    REG_ABORT_REASON,
    T_REACTION_THRESHOLD_MS,
)
from core.state_machine import STATES, TRANSITIONS
from core.metrics import AbortMetrics
from interfaces.plc_base import PLCBase
from services.redis_store import RedisStore
from services.sse_publisher import SSEPublisher


class AbortController:
    """Orquestra o ciclo de aborto seguro de missão.

    Uso típico:
        ctrl = AbortController(plc, store, publisher)
        ctrl.new_cycle()
        ctrl.start()                 # IDLE → RUNNING
        # ... missão em progresso ...
        ctrl.request_abort()         # RUNNING → ABORT_REQUESTED
        metrics = ctrl.run_abort_cycle()   # executa ABORTING→MITIGATING→RESETTING→ABORTED
        ctrl.recover()               # ABORTED → IDLE
    """

    def __init__(self, plc: PLCBase, store: RedisStore, publisher: SSEPublisher) -> None:
        self.plc       = plc
        self.store     = store
        self.publisher = publisher
        self.abort_id: str = ""
        self.metrics   = AbortMetrics()

        self.machine = Machine(
            model=self,
            states=STATES,
            transitions=TRANSITIONS,
            initial="IDLE",
            ignore_invalid_triggers=False,
        )

    # ------------------------------------------------------------------
    # Ciclo de vida
    # ------------------------------------------------------------------

    def new_cycle(self) -> str:
        """Prepara novo ciclo, gerando um abort_id único."""
        self.abort_id = str(uuid.uuid4())
        self.metrics  = AbortMetrics(abort_id=self.abort_id)
        logger.info(f"[AbortController] new_cycle abort_id={self.abort_id}")
        return self.abort_id

    def run_abort_cycle(self) -> dict:
        """Executa as etapas do aborto após request_abort() ter sido chamado.

        Espera-se que o estado atual seja ABORT_REQUESTED.
        Retorna as métricas do ciclo ao finalizar.
        """
        try:
            if not self.execute_abort():
                logger.warning(f"[{self.abort_id}] execute_abort bloqueado (aborto concorrente)")
                return self.metrics.to_dict()
            self.mitigate()
            self.reset_flags()
            self.complete()
        except Exception as exc:
            logger.exception(f"[{self.abort_id}] Falha durante ciclo de aborto: {exc}")
            try:
                self.fault()
            except MachineError:
                logger.error(
                    f"[{self.abort_id}] Não foi possível transitar para ERROR "
                    f"a partir de '{self.state}'"
                )
        return self.metrics.to_dict()

    # ------------------------------------------------------------------
    # Guards (conditions da FSM)
    # ------------------------------------------------------------------

    def _can_start(self) -> bool:
        """Verifica se todos os sistemas estão nominais (coil SYSTEM_OK)."""
        try:
            ok = self.plc.read_coil(COIL_SYSTEM_OK)
            if not ok:
                logger.warning(f"[{self.abort_id}] start bloqueado: sistemas não nominais")
            return ok
        except Exception as exc:
            logger.error(f"[{self.abort_id}] _can_start erro: {exc}")
            return False

    def _no_concurrent_abort(self) -> bool:
        """Garante idempotência via lock Redis (evita aborto duplo)."""
        acquired = self.store.acquire_lock(self.abort_id)
        if not acquired:
            logger.warning(
                f"[{self.abort_id}] execute_abort bloqueado: "
                "já existe aborto em progresso com este ID"
            )
        return acquired

    # ------------------------------------------------------------------
    # Callbacks de entrada de estado (on_enter_<ESTADO>)
    # ------------------------------------------------------------------

    def on_enter_RUNNING(self) -> None:
        self.metrics.t_start = time.perf_counter()
        self.store.set_state(self.abort_id, "RUNNING")
        self._publish("state_changed", "RUNNING")
        logger.info(f"[{self.abort_id}] RUNNING — missão iniciada")

    def on_enter_ABORT_REQUESTED(self) -> None:
        self.metrics.t_abort_requested = time.perf_counter()
        self._safe_plc(lambda: self.plc.write_coil(COIL_ABORT_REQUEST, True))
        self._safe_plc(lambda: self.plc.write_register(REG_ABORT_REASON, 1))
        self.store.set_state(self.abort_id, "ABORT_REQUESTED")
        self._publish("abort_requested", "ABORT_REQUESTED")
        logger.warning(f"[{self.abort_id}] ABORT_REQUESTED — aguardando execução")

    def on_enter_ABORTING(self) -> None:
        self.metrics.t_abort_started = time.perf_counter()
        self.metrics.t_reaction_ms   = (
            self.metrics.t_abort_started - self.metrics.t_abort_requested
        ) * 1000.0
        self._safe_plc(lambda: self.plc.write_coil(COIL_ABORT_ACTIVE, True))
        self.store.set_state(self.abort_id, "ABORTING")
        self._publish("abort_started", "ABORTING", {"t_reaction_ms": self.metrics.t_reaction_ms})
        if self.metrics.t_reaction_ms > T_REACTION_THRESHOLD_MS:
            logger.warning(
                f"[{self.abort_id}] Tempo de reação lento: "
                f"{self.metrics.t_reaction_ms:.1f}ms "
                f"(limiar={T_REACTION_THRESHOLD_MS}ms)"
            )
        else:
            logger.info(
                f"[{self.abort_id}] ABORTING — "
                f"t_reaction={self.metrics.t_reaction_ms:.1f}ms"
            )

    def on_enter_MITIGATING(self) -> None:
        self.metrics.t_mitigation_start = time.perf_counter()
        # Estas escritas são críticas; se falharem, a exceção propaga e aciona fault()
        self.plc.write_coil(COIL_ACTUATOR_STOP, True)
        self.plc.write_coil(COIL_TOOL_RETRACT,  True)
        self.store.set_state(self.abort_id, "MITIGATING")
        self._publish("state_changed", "MITIGATING")
        logger.info(f"[{self.abort_id}] MITIGATING — atuadores parados, ferramentas retraindo")

    def on_enter_RESETTING(self) -> None:
        self.metrics.t_mitigation_ms = (
            time.perf_counter() - self.metrics.t_mitigation_start
        ) * 1000.0
        # Limpa todos os flags no CLP
        self.plc.write_coil(COIL_ABORT_REQUEST, False)
        self.plc.write_coil(COIL_ABORT_ACTIVE,  False)
        self.plc.write_coil(COIL_ACTUATOR_STOP, False)
        self.plc.write_coil(COIL_TOOL_RETRACT,  False)
        self.plc.write_coil(COIL_RESET_DONE,    True)
        self.plc.write_register(REG_ABORT_REASON, 0)
        self.store.set_state(self.abort_id, "RESETTING")
        self._publish("state_changed", "RESETTING")
        logger.info(
            f"[{self.abort_id}] RESETTING — flags limpos, "
            f"t_mitigation={self.metrics.t_mitigation_ms:.1f}ms"
        )

    def on_enter_ABORTED(self) -> None:
        self.metrics.t_abort_total_ms = (
            time.perf_counter() - self.metrics.t_abort_started
        ) * 1000.0
        self._safe_plc(lambda: self.plc.write_coil(COIL_RESET_DONE, False))
        metrics_dict = self.metrics.to_dict()
        self.store.set_state(self.abort_id, "ABORTED")
        self.store.set_metrics(self.abort_id, metrics_dict)
        self.store.release_lock(self.abort_id)
        self._publish("abort_completed", "ABORTED", {"metrics": metrics_dict})
        logger.success(
            f"[{self.abort_id}] ABORTO CONCLUÍDO — "
            f"total={self.metrics.t_abort_total_ms:.1f}ms | "
            f"reação={self.metrics.t_reaction_ms:.1f}ms | "
            f"mitigação={self.metrics.t_mitigation_ms:.1f}ms"
        )

    def on_enter_IDLE(self) -> None:
        if self.abort_id:
            self.store.cleanup(self.abort_id)
        self._publish("state_changed", "IDLE")
        logger.info(f"[{self.abort_id or 'init'}] IDLE — pronto para novo ciclo")

    def on_enter_ERROR(self) -> None:
        self.store.set_state(self.abort_id, "ERROR")
        self.store.release_lock(self.abort_id)
        self._publish("abort_error", "ERROR", {"metrics": self.metrics.to_dict()})
        logger.error(f"[{self.abort_id}] ERROR — ciclo de aborto falhou")

    # ------------------------------------------------------------------
    # Helpers internos
    # ------------------------------------------------------------------

    def _publish(self, event_type: str, state: str, extra: dict | None = None) -> None:
        payload: dict = {
            "type":     event_type,
            "abort_id": self.abort_id,
            "state":    state,
        }
        if extra:
            payload.update(extra)
        self.publisher.publish(payload)

    def _safe_plc(self, fn) -> None:
        """Executa operação no CLP logando erros sem relançar."""
        try:
            fn()
        except Exception as exc:
            logger.error(f"[{self.abort_id}] Erro CLP (não crítico): {exc}")
