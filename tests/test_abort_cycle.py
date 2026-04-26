"""Testes de ciclos de aborto end-to-end.

Cobre:
  - Ciclo nominal completo
  - Verificação de sinais no CLP após aborto
  - Persistência no Redis
  - Eventos SSE publicados
  - Falha de CLP durante mitigação → ERROR
"""

import queue

import pytest

from config import (
    COIL_ABORT_ACTIVE,
    COIL_ABORT_REQUEST,
    COIL_ACTUATOR_STOP,
    COIL_RESET_DONE,
    COIL_SYSTEM_OK,
)


# ---------------------------------------------------------------------------
# Ciclo nominal
# ---------------------------------------------------------------------------

class TestNominalCycle:
    def test_full_cycle_reaches_aborted(self, controller):
        controller.start()
        controller.request_abort()
        controller.run_abort_cycle()
        assert controller.state == "ABORTED"

    def test_metrics_populated_after_cycle(self, controller):
        controller.start()
        controller.request_abort()
        metrics = controller.run_abort_cycle()
        assert metrics["t_reaction_ms"]    >= 0
        assert metrics["t_mitigation_ms"]  >= 0
        assert metrics["t_abort_total_ms"] >= 0

    def test_plc_abort_active_cleared_after_abort(self, controller, plc):
        controller.start()
        controller.request_abort()
        controller.run_abort_cycle()
        assert plc.read_coil(COIL_ABORT_ACTIVE)  is False
        assert plc.read_coil(COIL_ACTUATOR_STOP) is False
        assert plc.read_coil(COIL_ABORT_REQUEST) is False

    def test_redis_state_is_aborted(self, controller, store):
        controller.start()
        controller.request_abort()
        controller.run_abort_cycle()
        assert store.get_state(controller.abort_id) == "ABORTED"

    def test_metrics_persisted_to_redis(self, controller, store):
        controller.start()
        controller.request_abort()
        controller.run_abort_cycle()
        metrics = store.get_metrics(controller.abort_id)
        assert metrics is not None
        assert "t_reaction_ms" in metrics
        assert "t_abort_total_ms" in metrics

    def test_recover_returns_to_idle(self, controller):
        controller.start()
        controller.request_abort()
        controller.run_abort_cycle()
        controller.recover()
        assert controller.state == "IDLE"

    def test_redis_cleaned_up_after_recover(self, controller, store):
        controller.start()
        controller.request_abort()
        controller.run_abort_cycle()
        abort_id = controller.abort_id
        controller.recover()
        assert store.get_state(abort_id) is None

    def test_two_consecutive_cycles(self, controller):
        """Garante que o controlador pode ser reutilizado após recover."""
        for _ in range(2):
            controller.new_cycle()
            controller.start()
            controller.request_abort()
            controller.run_abort_cycle()
            assert controller.state == "ABORTED"
            controller.recover()
            assert controller.state == "IDLE"


# ---------------------------------------------------------------------------
# Cenários de falha
# ---------------------------------------------------------------------------

class TestFaultScenarios:
    def test_plc_fault_during_mitigation_leads_to_error(self, controller, plc):
        """Falha no CLP ao parar atuadores → ciclo vai para ERROR."""
        controller.start()
        controller.request_abort()
        plc.inject_fault(COIL_ACTUATOR_STOP)
        controller.run_abort_cycle()
        assert controller.state == "ERROR"

    def test_system_not_nominal_blocks_start(self, controller, plc):
        plc.write_coil(COIL_SYSTEM_OK, False)
        ok = controller.start()
        assert not ok
        assert controller.state == "IDLE"

    def test_concurrent_abort_does_not_duplicate(self, controller, store):
        """run_abort_cycle com lock já adquirido retorna sem duplicar aborto."""
        from core.abort_controller import AbortController
        from interfaces.plc_mock import PLCMock
        from services.sse_publisher import SSEPublisher

        controller.start()
        controller.request_abort()
        controller.execute_abort()  # adquire lock; estado = ABORTING

        # Segundo processo com mesmo abort_id
        ctrl2 = AbortController(PLCMock(latency_ms=0), store, SSEPublisher())
        ctrl2.abort_id = controller.abort_id
        ctrl2.state    = "ABORT_REQUESTED"
        metrics = ctrl2.run_abort_cycle()   # execute_abort retorna False → retorno antecipado
        assert ctrl2.state == "ABORT_REQUESTED"
        assert metrics["t_reaction_ms"] == 0.0  # métricas vazias (ciclo não executou)


# ---------------------------------------------------------------------------
# Eventos SSE
# ---------------------------------------------------------------------------

class TestSSEEvents:
    def _drain(self, q: queue.Queue) -> list[dict]:
        events = []
        while True:
            try:
                events.append(q.get_nowait())
            except queue.Empty:
                break
        return events

    def test_all_expected_events_published(self, controller, publisher):
        q = publisher.subscribe()
        controller.start()
        controller.request_abort()
        controller.run_abort_cycle()

        types = [e["type"] for e in self._drain(q)]
        assert "state_changed"   in types  # RUNNING
        assert "abort_requested" in types
        assert "abort_started"   in types
        assert "state_changed"   in types  # MITIGATING
        assert "state_changed"   in types  # RESETTING
        assert "abort_completed" in types

    def test_abort_completed_contains_metrics(self, controller, publisher):
        q = publisher.subscribe()
        controller.start()
        controller.request_abort()
        controller.run_abort_cycle()

        events = self._drain(q)
        completed = next(e for e in events if e["type"] == "abort_completed")
        assert "metrics" in completed
        assert completed["metrics"]["t_reaction_ms"] >= 0

    def test_error_event_published_on_fault(self, controller, publisher, plc):
        q = publisher.subscribe()
        controller.start()
        controller.request_abort()
        plc.inject_fault(COIL_ACTUATOR_STOP)
        controller.run_abort_cycle()

        types = [e["type"] for e in self._drain(q)]
        assert "abort_error" in types

    def test_event_contains_abort_id(self, controller, publisher):
        q = publisher.subscribe()
        abort_id = controller.abort_id
        controller.start()

        events = self._drain(q)
        assert all(e["abort_id"] == abort_id for e in events)
