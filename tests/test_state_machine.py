"""Testes da máquina de estados.

Cobre:
  - Todas as transições válidas
  - Guards: start bloqueado, execute_abort concorrente bloqueado
  - Transições inválidas (devem lançar MachineError)
"""

import pytest
from transitions.core import MachineError

from config import COIL_SYSTEM_OK
from core.abort_controller import AbortController
from services.sse_publisher import SSEPublisher
from interfaces.plc_mock import PLCMock


# ---------------------------------------------------------------------------
# Transições válidas
# ---------------------------------------------------------------------------

class TestValidTransitions:
    def test_idle_to_running(self, controller):
        assert controller.state == "IDLE"
        ok = controller.start()
        assert ok
        assert controller.state == "RUNNING"

    def test_running_to_abort_requested(self, controller):
        controller.start()
        controller.request_abort()
        assert controller.state == "ABORT_REQUESTED"

    def test_abort_requested_to_aborting(self, controller):
        controller.start()
        controller.request_abort()
        ok = controller.execute_abort()
        assert ok
        assert controller.state == "ABORTING"

    def test_aborting_to_mitigating(self, controller):
        controller.start()
        controller.request_abort()
        controller.execute_abort()
        controller.mitigate()
        assert controller.state == "MITIGATING"

    def test_mitigating_to_resetting(self, controller):
        controller.start()
        controller.request_abort()
        controller.execute_abort()
        controller.mitigate()
        controller.reset_flags()
        assert controller.state == "RESETTING"

    def test_resetting_to_aborted(self, controller):
        controller.start()
        controller.request_abort()
        controller.execute_abort()
        controller.mitigate()
        controller.reset_flags()
        controller.complete()
        assert controller.state == "ABORTED"

    def test_aborted_to_idle(self, controller):
        controller.start()
        controller.request_abort()
        controller.execute_abort()
        controller.mitigate()
        controller.reset_flags()
        controller.complete()
        controller.recover()
        assert controller.state == "IDLE"

    def test_fault_from_running(self, controller):
        controller.start()
        controller.fault()
        assert controller.state == "ERROR"

    def test_fault_from_aborting(self, controller):
        controller.start()
        controller.request_abort()
        controller.execute_abort()
        controller.fault()
        assert controller.state == "ERROR"

    def test_fault_from_mitigating(self, controller):
        controller.start()
        controller.request_abort()
        controller.execute_abort()
        controller.mitigate()
        controller.fault()
        assert controller.state == "ERROR"

    def test_fault_from_resetting(self, controller):
        controller.start()
        controller.request_abort()
        controller.execute_abort()
        controller.mitigate()
        controller.reset_flags()
        controller.fault()
        assert controller.state == "ERROR"


# ---------------------------------------------------------------------------
# Guards
# ---------------------------------------------------------------------------

class TestGuards:
    def test_start_blocked_when_not_nominal(self, controller, plc):
        plc.write_coil(COIL_SYSTEM_OK, False)
        ok = controller.start()
        assert not ok
        assert controller.state == "IDLE"

    def test_start_allowed_when_nominal(self, controller, plc):
        plc.write_coil(COIL_SYSTEM_OK, True)
        ok = controller.start()
        assert ok

    def test_execute_abort_blocked_on_concurrent_lock(self, controller, store):
        """Segundo aborto com o mesmo abort_id deve ser bloqueado pelo lock Redis."""
        controller.start()
        controller.request_abort()
        controller.execute_abort()  # adquire o lock; estado = ABORTING

        # Simula segundo processo com mesmo abort_id chegando em ABORT_REQUESTED
        ctrl2 = AbortController(PLCMock(latency_ms=0), store, SSEPublisher())
        ctrl2.abort_id = controller.abort_id
        ctrl2.state    = "ABORT_REQUESTED"
        ok = ctrl2.execute_abort()
        assert not ok  # lock já está adquirido


# ---------------------------------------------------------------------------
# Transições inválidas
# ---------------------------------------------------------------------------

class TestInvalidTransitions:
    def test_request_abort_from_idle_raises(self, controller):
        with pytest.raises(MachineError):
            controller.request_abort()

    def test_complete_from_idle_raises(self, controller):
        with pytest.raises(MachineError):
            controller.complete()

    def test_start_from_running_raises(self, controller):
        controller.start()
        with pytest.raises(MachineError):
            controller.start()

    def test_recover_from_running_raises(self, controller):
        controller.start()
        with pytest.raises(MachineError):
            controller.recover()

    def test_fault_from_idle_raises(self, controller):
        with pytest.raises(MachineError):
            controller.fault()

    def test_fault_from_aborted_raises(self, controller):
        controller.start()
        controller.request_abort()
        controller.execute_abort()
        controller.mitigate()
        controller.reset_flags()
        controller.complete()
        with pytest.raises(MachineError):
            controller.fault()
