"""Implementação real de CLP via Modbus TCP (pymodbus 3.x).

Requer CLP físico ou simulador Modbus acessível na rede.
Usa a mesma interface de PLCBase, permitindo troca transparente com PLCMock.
"""

from loguru import logger

from config import PLC_HOST, PLC_PORT, PLC_UNIT_ID, PLC_TIMEOUT
from interfaces.plc_base import PLCBase

try:
    from pymodbus.client import ModbusTcpClient
    from pymodbus.exceptions import ModbusException
    _PYMODBUS_AVAILABLE = True
except ImportError:
    _PYMODBUS_AVAILABLE = False


class PLCModbus(PLCBase):
    """CLP real via Modbus TCP."""

    def __init__(
        self,
        host:    str   = PLC_HOST,
        port:    int   = PLC_PORT,
        unit_id: int   = PLC_UNIT_ID,
        timeout: float = PLC_TIMEOUT,
    ) -> None:
        if not _PYMODBUS_AVAILABLE:
            raise ImportError("pymodbus não instalado. Execute: pip install pymodbus")
        self._unit_id = unit_id
        self._client  = ModbusTcpClient(host, port=port, timeout=timeout)
        logger.info(f"[PLCModbus] configured host={host}:{port} unit={unit_id}")

    def connect(self) -> bool:
        result = self._client.connect()
        logger.info(f"[PLCModbus] connect → {result}")
        return result

    def disconnect(self) -> None:
        self._client.close()
        logger.info("[PLCModbus] disconnected")

    def is_connected(self) -> bool:
        return self._client.connected

    # ------------------------------------------------------------------

    def read_coil(self, address: int) -> bool:
        rr = self._client.read_coils(address, count=1, slave=self._unit_id)
        if rr.isError():
            raise ConnectionError(f"Modbus read_coil error addr={address}: {rr}")
        return bool(rr.bits[0])

    def write_coil(self, address: int, value: bool) -> bool:
        rr = self._client.write_coil(address, value, slave=self._unit_id)
        if rr.isError():
            raise ConnectionError(f"Modbus write_coil error addr={address}: {rr}")
        return True

    def read_register(self, address: int) -> int:
        rr = self._client.read_holding_registers(address, count=1, slave=self._unit_id)
        if rr.isError():
            raise ConnectionError(f"Modbus read_register error addr={address}: {rr}")
        return rr.registers[0]

    def write_register(self, address: int, value: int) -> bool:
        rr = self._client.write_register(address, value, slave=self._unit_id)
        if rr.isError():
            raise ConnectionError(f"Modbus write_register error addr={address}: {rr}")
        return True
