import time
import threading

from loguru import logger

from config import PLC_MOCK_LATENCY_MS
from interfaces.plc_base import PLCBase


class PLCMock(PLCBase):
    """Mock in-memory do CLP.

    Simula registros Modbus com dicionários thread-safe.
    Suporta injeção de latência e falhas para testes.
    """

    def __init__(self, latency_ms: float = PLC_MOCK_LATENCY_MS) -> None:
        self._coils:     dict[int, bool] = {}
        self._registers: dict[int, int]  = {}
        self._fault_coils: set[int]      = set()  # endereços que simulam falha
        self._latency_s  = latency_ms / 1000.0
        self._connected  = False
        self._lock       = threading.Lock()

    # ------------------------------------------------------------------
    # Ciclo de vida
    # ------------------------------------------------------------------

    def connect(self) -> bool:
        self._connected = True
        logger.debug("[PLCMock] connected")
        return True

    def disconnect(self) -> None:
        self._connected = False
        logger.debug("[PLCMock] disconnected")

    def is_connected(self) -> bool:
        return self._connected

    # ------------------------------------------------------------------
    # Injeção de falhas (uso em testes)
    # ------------------------------------------------------------------

    def inject_fault(self, address: int) -> None:
        """Faz qualquer operação no endereço lançar ConnectionError."""
        self._fault_coils.add(address)

    def clear_fault(self, address: int) -> None:
        self._fault_coils.discard(address)

    # ------------------------------------------------------------------
    # Operações de coil
    # ------------------------------------------------------------------

    def read_coil(self, address: int) -> bool:
        self._simulate_latency()
        if address in self._fault_coils:
            raise ConnectionError(f"PLCMock: simulated fault on coil {address}")
        with self._lock:
            value = self._coils.get(address, False)
        logger.debug(f"[PLCMock] read_coil  addr={address} → {value}")
        return value

    def write_coil(self, address: int, value: bool) -> bool:
        self._simulate_latency()
        if address in self._fault_coils:
            raise ConnectionError(f"PLCMock: simulated fault on coil {address}")
        with self._lock:
            self._coils[address] = value
        logger.debug(f"[PLCMock] write_coil addr={address} ← {value}")
        return True

    # ------------------------------------------------------------------
    # Operações de registrador
    # ------------------------------------------------------------------

    def read_register(self, address: int) -> int:
        self._simulate_latency()
        with self._lock:
            value = self._registers.get(address, 0)
        logger.debug(f"[PLCMock] read_register  addr={address} → {value}")
        return value

    def write_register(self, address: int, value: int) -> bool:
        self._simulate_latency()
        with self._lock:
            self._registers[address] = value
        logger.debug(f"[PLCMock] write_register addr={address} ← {value}")
        return True

    # ------------------------------------------------------------------

    def _simulate_latency(self) -> None:
        if self._latency_s > 0:
            time.sleep(self._latency_s)
