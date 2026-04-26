# Arquitetura — Sistema de Aborto Seguro de Missões

**TCC — Luana Aparecida Gomes | UFSC — Engenharia Mecatrônica**
Orientadora: Prof. Dra. Tatiana Renata Garcia

---

## Visão Geral

O sistema implementa uma arquitetura de referência para execução segura de
ciclos de aborto de missão em ambientes de automação industrial, integrando:

- **Máquina de estados** (`transitions`) — lógica de aborto determinística
- **CLP via Modbus TCP** (`pymodbus`) — leitura/escrita de sinais físicos
- **Estado compartilhado** (`Redis`) — consistência entre processos e idempotência
- **Notificação em tempo real** (`SSE / FastAPI`) — observabilidade para dashboards
- **Logging estruturado** (`Loguru`) — rastreabilidade por `abort_id`

---

## Stack de Bibliotecas

| Camada | Biblioteca | Versão | Justificativa |
|---|---|---|---|
| Máquina de estados | `transitions` | 0.9 | API declarativa, callbacks `on_enter_*`, thread-safe |
| CLP / Modbus | `pymodbus` | 3.6 | Protocolo industrial padrão; mock sem hardware |
| Estado compartilhado | `redis-py` | 5.0 | SET NX para lock; TTL; decode_responses |
| API / SSE | `fastapi` + `sse-starlette` | 0.110 / 2.0 | Async nativo; SSE sem WebSocket |
| Servidor | `uvicorn` | 0.29 | ASGI de alta performance |
| Logging | `loguru` | 0.7 | JSON / colorido, rotação, rastreamento por ID |
| Testes | `pytest` + `fakeredis` | 8.1 / 2.21 | Redis em memória; sem infra externa |

---

## Estrutura de Arquivos

```
abort_system/
├── config.py                 # Endereços de coils, Redis, timeouts, limiares
├── main.py                   # Entrypoint: simulação + API em thread separada
│
├── core/
│   ├── state_machine.py      # Estados e transições (constantes)
│   ├── abort_controller.py   # Orquestrador / model da FSM
│   └── metrics.py            # Dataclass AbortMetrics
│
├── interfaces/
│   ├── plc_base.py           # ABC da interface CLP
│   ├── plc_mock.py           # Mock in-memory com injeção de falhas
│   └── plc_modbus.py         # Implementação real Modbus TCP
│
├── services/
│   ├── redis_store.py        # Estado, métricas e lock no Redis
│   └── sse_publisher.py      # Distribuição de eventos SSE via Queue
│
├── api/
│   └── app.py                # FastAPI: /events, /start, /abort, /recover, /status
│
└── tests/
    ├── conftest.py            # Fixtures: plc, store, publisher, controller
    ├── test_state_machine.py  # Transições, guards, inválidas
    ├── test_abort_cycle.py    # Ciclos E2E, falhas, SSE
    └── test_metrics.py        # t_reaction, t_total, serialização
```

---

## Máquina de Estados

```
                    _can_start
IDLE ───start──────────────────────► RUNNING
                                         │
                                   request_abort
                                         │
                                         ▼
                               ABORT_REQUESTED
                                         │
                              _no_concurrent_abort
                               execute_abort
                                         │
                                         ▼
                                     ABORTING ────────────────────┐
                                         │                        │
                                     mitigate                  fault
                                         │                        │
                                         ▼                        ▼
                                   MITIGATING ──fault──────► ERROR
                                         │
                                   reset_flags
                                         │
                                         ▼
                                    RESETTING ──fault──────► ERROR
                                         │
                                     complete
                                         │
                                         ▼
                                     ABORTED ───recover──► IDLE
```

### Guards (pré-condições)

| Guard | Transição | Condição |
|---|---|---|
| `_can_start` | IDLE → RUNNING | CLP: `COIL_SYSTEM_OK = True` |
| `_no_concurrent_abort` | ABORT_REQUESTED → ABORTING | Redis SET NX bem-sucedido |

### Ações por estado (`on_enter_*`)

| Estado | Ações no CLP | Redis | SSE |
|---|---|---|---|
| RUNNING | — | `set_state("RUNNING")` | `state_changed` |
| ABORT_REQUESTED | `ABORT_REQUEST=1`, `REG_REASON=1` | `set_state` | `abort_requested` |
| ABORTING | `ABORT_ACTIVE=1` | `set_state` | `abort_started` + `t_reaction_ms` |
| MITIGATING | `ACTUATOR_STOP=1`, `TOOL_RETRACT=1` | `set_state` | `state_changed` |
| RESETTING | Limpa todos os coils, `RESET_DONE=1` | `set_state` | `state_changed` |
| ABORTED | `RESET_DONE=0` | `set_state`, `set_metrics`, `release_lock` | `abort_completed` + métricas |
| IDLE | — | `cleanup` | `state_changed` |
| ERROR | — | `set_state("ERROR")`, `release_lock` | `abort_error` |

---

## Mapa de Endereços CLP (Modbus)

| Endereço | Tipo | Direção | Descrição |
|---|---|---|---|
| Coil 0 | `COIL_SYSTEM_OK` | Input | Todos os sistemas nominais |
| Coil 1 | `COIL_ABORT_REQUEST` | Output | Sinaliza requisição de aborto |
| Coil 2 | `COIL_ABORT_ACTIVE` | Output | Aborto em execução |
| Coil 3 | `COIL_ACTUATOR_STOP` | Output | Parar atuadores |
| Coil 4 | `COIL_TOOL_RETRACT` | Output | Retrair ferramentas |
| Coil 5 | `COIL_RESET_DONE` | Output | Reset concluído |
| HR 0 | `REG_ABORT_REASON` | Output | Código de razão do aborto |
| HR 1 | `REG_CYCLE_COUNT` | I/O | Contador de ciclos |

---

## Chaves Redis

| Chave | Tipo | TTL | Conteúdo |
|---|---|---|---|
| `abort:{id}:state` | String | 3600s | Estado atual (ex: `"ABORTING"`) |
| `abort:{id}:metrics` | String (JSON) | 3600s | `{t_reaction_ms, t_mitigation_ms, t_abort_total_ms}` |
| `abort:{id}:lock` | String (NX) | 30s | Lock de idempotência (`"1"`) |

---

## API REST + SSE

| Método | Endpoint | Descrição |
|---|---|---|
| `GET` | `/events` | Stream SSE — eventos em tempo real |
| `POST` | `/start` | Inicia missão (IDLE → RUNNING) |
| `POST` | `/abort` | Executa ciclo completo de aborto |
| `POST` | `/recover` | Retorna ao IDLE após aborto |
| `GET` | `/status` | Estado atual + métricas |
| `GET` | `/docs` | Swagger UI automático (FastAPI) |

### Eventos SSE

```json
{ "type": "abort_started",  "abort_id": "...", "state": "ABORTING",  "t_reaction_ms": 12.4 }
{ "type": "abort_completed","abort_id": "...", "state": "ABORTED",   "metrics": { ... } }
{ "type": "abort_error",    "abort_id": "...", "state": "ERROR",     "metrics": { ... } }
{ "type": "state_changed",  "abort_id": "...", "state": "MITIGATING" }
{ "type": "ping",           "data": "" }
```

---

## Métricas

| Métrica | Definição | Limiar de alerta |
|---|---|---|
| `t_reaction_ms` | `t(ABORTING) − t(ABORT_REQUESTED)` | > 500 ms → `WARNING` |
| `t_mitigation_ms` | `t(RESETTING) − t(MITIGATING)` | — |
| `t_abort_total_ms` | `t(ABORTED) − t(ABORTING)` | — |

---

## Como Executar

```bash
cd abort_system
pip install -r requirements.txt

# Testes (sem Redis real, sem CLP físico)
pytest tests/ -v

# Simulação completa
python main.py

# API (em terminal separado após main.py estar rodando)
curl -N http://localhost:8000/events          # SSE stream
curl -X POST http://localhost:8000/start
curl -X POST http://localhost:8000/abort
curl http://localhost:8000/status
```

---

## Referências

- LEVITIN, G.; FINKELSTEIN, M.; HUANG, H.-Z. *Optimal mission abort policies for multistate systems*. Reliability Engineering & System Safety, 2020.
- LEVITIN, G.; FINKELSTEIN, M.; DAI, Y. *State-based mission abort policies for multistate systems*. Reliability Engineering & System Safety, 2020.
- WANG et al. *Optimal mission abort policy with multiple abort criteria for a balanced system with multi-state components*. Reliability Engineering & System Safety, 2021.
