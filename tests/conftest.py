import pytest
import fakeredis

from config import COIL_SYSTEM_OK
from interfaces.plc_mock import PLCMock
from services.redis_store import RedisStore
from services.sse_publisher import SSEPublisher
from core.abort_controller import AbortController


@pytest.fixture
def plc() -> PLCMock:
    """CLP mock sem latência, com SYSTEM_OK=True."""
    mock = PLCMock(latency_ms=0)
    mock.connect()
    mock.write_coil(COIL_SYSTEM_OK, True)
    return mock


@pytest.fixture
def store() -> RedisStore:
    """Redis em memória (fakeredis) — sem dependência de servidor real."""
    r = fakeredis.FakeRedis(decode_responses=True)
    return RedisStore(r)


@pytest.fixture
def publisher() -> SSEPublisher:
    return SSEPublisher()


@pytest.fixture
def controller(plc, store, publisher) -> AbortController:
    """Controlador pronto para uso com new_cycle() já chamado."""
    ctrl = AbortController(plc, store, publisher)
    ctrl.new_cycle()
    return ctrl
