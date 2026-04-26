"""Testes de métricas de tempo do ciclo de aborto.

Cobre:
  - Cálculo correto de t_reaction, t_mitigation, t_abort_total
  - t_reaction abaixo do limiar de 500ms no mock
  - Serialização to_dict()
  - Reset de métricas
"""

import time

import pytest

from config import T_REACTION_THRESHOLD_MS
from core.metrics import AbortMetrics


# ---------------------------------------------------------------------------
# Unidade: AbortMetrics
# ---------------------------------------------------------------------------

class TestAbortMetrics:
    def test_to_dict_structure(self):
        m = AbortMetrics(abort_id="abc-123")
        m.t_reaction_ms    = 42.5
        m.t_mitigation_ms  = 15.2
        m.t_abort_total_ms = 120.3
        d = m.to_dict()
        assert d["abort_id"]         == "abc-123"
        assert d["t_reaction_ms"]    == 42.5
        assert d["t_mitigation_ms"]  == 15.2
        assert d["t_abort_total_ms"] == 120.3

    def test_to_dict_rounds_to_3_decimals(self):
        m = AbortMetrics()
        m.t_reaction_ms = 42.123456
        d = m.to_dict()
        assert d["t_reaction_ms"] == 42.123

    def test_reset_clears_all_values(self):
        m = AbortMetrics(abort_id="x")
        m.t_reaction_ms    = 100.0
        m.t_mitigation_ms  = 50.0
        m.t_abort_total_ms = 300.0
        m.t_start          = time.perf_counter()
        m.reset()
        assert m.t_reaction_ms    == 0.0
        assert m.t_mitigation_ms  == 0.0
        assert m.t_abort_total_ms == 0.0
        assert m.t_start          == 0.0

    def test_reaction_time_calculation(self):
        m = AbortMetrics()
        m.t_abort_requested = time.perf_counter()
        time.sleep(0.010)  # 10ms
        m.t_abort_started   = time.perf_counter()
        m.t_reaction_ms     = (m.t_abort_started - m.t_abort_requested) * 1000.0
        # Deve estar entre 5ms e 100ms (margem generosa para CI)
        assert 5.0 <= m.t_reaction_ms <= 100.0


# ---------------------------------------------------------------------------
# Integração: métricas geradas pelo controlador
# ---------------------------------------------------------------------------

class TestControllerMetrics:
    def test_reaction_time_under_threshold_in_mock(self, controller):
        """No mock (sem latência real), t_reaction deve ser < 500ms."""
        controller.start()
        controller.request_abort()
        controller.execute_abort()
        assert controller.metrics.t_reaction_ms < T_REACTION_THRESHOLD_MS

    def test_all_metrics_positive_after_cycle(self, controller):
        controller.start()
        controller.request_abort()
        controller.run_abort_cycle()
        assert controller.metrics.t_reaction_ms    > 0
        assert controller.metrics.t_mitigation_ms  > 0
        assert controller.metrics.t_abort_total_ms > 0

    def test_abort_total_greater_than_reaction(self, controller):
        """t_abort_total deve incluir t_reaction e ser maior."""
        controller.start()
        controller.request_abort()
        controller.run_abort_cycle()
        assert controller.metrics.t_abort_total_ms >= controller.metrics.t_reaction_ms

    def test_metrics_reset_on_new_cycle(self, controller):
        controller.start()
        controller.request_abort()
        controller.run_abort_cycle()
        first_total = controller.metrics.t_abort_total_ms
        assert first_total > 0

        controller.recover()
        controller.new_cycle()
        assert controller.metrics.t_abort_total_ms == 0.0

    def test_metrics_dict_from_run_abort_cycle(self, controller):
        controller.start()
        controller.request_abort()
        metrics = controller.run_abort_cycle()
        assert isinstance(metrics, dict)
        assert "abort_id"         in metrics
        assert "t_reaction_ms"    in metrics
        assert "t_mitigation_ms"  in metrics
        assert "t_abort_total_ms" in metrics
