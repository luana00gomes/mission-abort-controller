import os

# ---------------------------------------------------------------------------
# CLP — endereços de coils (0-based)
# ---------------------------------------------------------------------------
COIL_SYSTEM_OK      = 0  # (input)  todos os sistemas nominais
COIL_ABORT_REQUEST  = 1  # (output) sinaliza ao CLP que aborto foi requisitado
COIL_ABORT_ACTIVE   = 2  # (output) aborto em execução
COIL_ACTUATOR_STOP  = 3  # (output) parar todos os atuadores
COIL_TOOL_RETRACT   = 4  # (output) retrair ferramentas / cabeça
COIL_RESET_DONE     = 5  # (output) sinaliza conclusão do reset

# CLP — registros holding (0-based)
REG_ABORT_REASON    = 0  # código de razão do aborto (0 = nenhum)
REG_CYCLE_COUNT     = 1  # contador de ciclos realizados

# ---------------------------------------------------------------------------
# Conexão com o CLP real (Modbus TCP)
# ---------------------------------------------------------------------------
PLC_HOST    = os.getenv("PLC_HOST",    "127.0.0.1")
PLC_PORT    = int(os.getenv("PLC_PORT",    "502"))
PLC_UNIT_ID = int(os.getenv("PLC_UNIT_ID", "1"))
PLC_TIMEOUT = float(os.getenv("PLC_TIMEOUT", "2.0"))

# ---------------------------------------------------------------------------
# Redis
# ---------------------------------------------------------------------------
REDIS_HOST      = os.getenv("REDIS_HOST", "127.0.0.1")
REDIS_PORT      = int(os.getenv("REDIS_PORT", "6379"))
REDIS_DB        = int(os.getenv("REDIS_DB",   "0"))
REDIS_STATE_TTL = 3600  # TTL do estado armazenado (s)
REDIS_LOCK_TTL  = 30    # TTL do lock anti-aborto duplo (s)

# ---------------------------------------------------------------------------
# Métricas e alertas
# ---------------------------------------------------------------------------
T_REACTION_THRESHOLD_MS = 500.0  # alerta se t_reaction ultrapassar este valor

# ---------------------------------------------------------------------------
# Modo de simulação (usa PLCMock + fakeredis)
# ---------------------------------------------------------------------------
SIMULATION_MODE      = os.getenv("SIMULATION_MODE", "true").lower() == "true"
PLC_MOCK_LATENCY_MS  = float(os.getenv("PLC_MOCK_LATENCY_MS", "5"))
