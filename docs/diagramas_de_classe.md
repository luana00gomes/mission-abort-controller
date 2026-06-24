# Diagramas de Classe — Sistema de Abort

## 1. Diagrama de Classes Principal

```mermaid
classDiagram
    direction TB

    %% ─── Interfaces / PLC ────────────────────────────────────────────────────
    class PLCBase {
        <<abstract>>
        +connect() bool
        +disconnect() void
        +is_connected() bool
        +read_coil(address: int) bool
        +write_coil(address: int, value: bool) bool
        +read_register(address: int) int
        +write_register(address: int, value: int) bool
    }

    class PLCMock {
        -_coils: dict~int, bool~
        -_registers: dict~int, int~
        -_fault_coils: set~int~
        -_latency_s: float
        -_connected: bool
        -_lock: Lock
        +connect() bool
        +disconnect() void
        +is_connected() bool
        +inject_fault(address: int) void
        +clear_fault(address: int) void
        +read_coil(address: int) bool
        +write_coil(address: int, value: bool) bool
        +read_register(address: int) int
        +write_register(address: int, value: int) bool
        -_simulate_latency() void
    }

    class PLCModbus {
        -_unit_id: int
        -_client: ModbusTcpClient
        +__init__(host: str, port: int, unit_id: int, timeout: float)
        +connect() bool
        +disconnect() void
        +is_connected() bool
        +read_coil(address: int) bool
        +write_coil(address: int, value: bool) bool
        +read_register(address: int) int
        +write_register(address: int, value: int) bool
    }

    PLCBase <|-- PLCMock : herda
    PLCBase <|-- PLCModbus : herda

    %% ─── Core ────────────────────────────────────────────────────────────────
    class AbortMetrics {
        <<dataclass>>
        +abort_id: str
        +t_start: float
        +t_abort_requested: float
        +t_abort_started: float
        +t_mitigation_start: float
        +t_reaction_ms: float
        +t_mitigation_ms: float
        +t_abort_total_ms: float
        +reset() void
        +to_dict() dict
    }

    class AbortController {
        +plc: PLCBase
        +store: RedisStore
        +publisher: SSEPublisher
        +abort_id: str
        +metrics: AbortMetrics
        +state: str
        +machine: Machine
        +__init__(plc, store, publisher)
        +new_cycle() str
        +run_abort_cycle() dict
        +on_enter_RUNNING() void
        +on_enter_ABORT_REQUESTED() void
        +on_enter_ABORTING() void
        +on_enter_MITIGATING() void
        +on_enter_RESETTING() void
        +on_enter_ABORTED() void
        +on_enter_IDLE() void
        +on_enter_ERROR() void
        -_can_start() bool
        -_no_concurrent_abort() bool
        -_publish(event_type, state, extra) void
        -_safe_plc(fn) void
    }

    %% ─── Services ────────────────────────────────────────────────────────────
    class RedisStore {
        -_r: Redis
        +__init__(client)
        +set_state(abort_id: str, state: str) void
        +get_state(abort_id: str) str
        +set_metrics(abort_id: str, metrics: dict) void
        +get_metrics(abort_id: str) dict
        +acquire_lock(abort_id: str) bool
        +release_lock(abort_id: str) void
        +cleanup(abort_id: str) void
    }

    class SSEPublisher {
        -_subscribers: list~Queue~
        -_lock: Lock
        +subscribe() Queue
        +unsubscribe(q: Queue) void
        +publish(event: dict) void
        +subscriber_count: int
    }

    %% ─── Relações ────────────────────────────────────────────────────────────
    AbortController *-- AbortMetrics       : compõe
    AbortController o-- PLCBase            : usa
    AbortController o-- RedisStore         : usa
    AbortController o-- SSEPublisher       : usa
```

---

## 2. Diagrama de Pacotes / Módulos

```mermaid
classDiagram
    direction LR

    class interfaces {
        <<package>>
        PLCBase
        PLCMock
        PLCModbus
    }

    class core {
        <<package>>
        AbortController
        AbortMetrics
        StateMachine
    }

    class services {
        <<package>>
        RedisStore
        SSEPublisher
    }

    class api {
        <<package>>
        FastAPI app
        /start
        /abort
        /recover
        /status
        /events (SSE)
    }

    class config {
        <<module>>
        COIL_SYSTEM_OK: int
        COIL_ABORT_REQUEST: int
        COIL_ABORT_ACTIVE: int
        COIL_ACTUATOR_STOP: int
        COIL_TOOL_RETRACT: int
        COIL_RESET_DONE: int
        REG_ABORT_REASON: int
        REG_CYCLE_COUNT: int
        PLC_HOST: str
        PLC_PORT: int
        REDIS_HOST: str
        REDIS_STATE_TTL: int
        REDIS_LOCK_TTL: int
        T_REACTION_THRESHOLD_MS: float
    }

    core --> interfaces : depende
    core --> services   : depende
    api  --> core       : usa
    core --> config     : lê
    api  --> config     : lê
```

---

## 3. Máquina de Estados (diagrama de estados UML)

```mermaid
stateDiagram-v2
    [*] --> IDLE

    IDLE            --> RUNNING          : start()\n[_can_start]
    RUNNING         --> ABORT_REQUESTED  : request_abort()
    ABORT_REQUESTED --> ABORTING         : execute_abort()\n[_no_concurrent_abort]
    ABORTING        --> MITIGATING       : mitigate()
    MITIGATING      --> RESETTING        : reset_flags()
    RESETTING       --> ABORTED          : complete()
    ABORTED         --> IDLE             : recover()

    RUNNING         --> ERROR : fault()
    ABORT_REQUESTED --> ERROR : fault()
    ABORTING        --> ERROR : fault()
    MITIGATING      --> ERROR : fault()
    RESETTING       --> ERROR : fault()

    ERROR           --> [*]
```

---

## 4. Sequência de um Ciclo de Abort Completo

```mermaid
sequenceDiagram
    participant Cliente as Cliente HTTP
    participant API as FastAPI
    participant AC as AbortController
    participant PLC as PLCBase
    participant Redis as RedisStore
    participant SSE as SSEPublisher

    Cliente->>API: POST /start
    API->>AC: new_cycle() → abort_id
    API->>AC: start()
    AC->>PLC: read_coil(SYSTEM_OK)
    PLC-->>AC: true
    AC->>SSE: publish("state_changed", RUNNING)
    API-->>Cliente: {abort_id, state: RUNNING}

    Cliente->>API: POST /abort
    API->>AC: request_abort()
    AC->>PLC: write_coil(ABORT_REQUEST, 1)
    AC->>PLC: write_register(ABORT_REASON, 1)
    AC->>SSE: publish("abort_requested", ABORT_REQUESTED)

    API->>AC: run_abort_cycle()
    AC->>Redis: acquire_lock(abort_id)
    Redis-->>AC: true
    AC->>PLC: write_coil(ABORT_ACTIVE, 1)
    AC->>SSE: publish("abort_started", ABORTING, t_reaction_ms)

    AC->>PLC: write_coil(ACTUATOR_STOP, 1)
    AC->>PLC: write_coil(TOOL_RETRACT, 1)
    AC->>SSE: publish("state_changed", MITIGATING)

    AC->>PLC: write_coil(RESET_DONE, 1)
    AC->>SSE: publish("state_changed", RESETTING)

    AC->>Redis: set_metrics(abort_id, metrics)
    AC->>Redis: release_lock(abort_id)
    AC->>SSE: publish("abort_completed", ABORTED, metrics)
    AC-->>API: {abort_id, t_reaction_ms, t_mitigation_ms, t_abort_total_ms}
    API-->>Cliente: metrics dict

    Cliente->>API: POST /recover
    API->>AC: recover()
    AC->>Redis: cleanup(abort_id)
    AC->>SSE: publish("state_changed", IDLE)
    API-->>Cliente: {state: IDLE}
```

---

## 5. Hierarquia de Herança e Composição (visão detalhada)

```mermaid
classDiagram
    direction TB

    class PLCBase {
        <<abstract>>
    }
    class PLCMock {
        Simulação em memória\ncom injeção de falhas
    }
    class PLCModbus {
        Comunicação real\nModbus TCP (pymodbus)
    }

    PLCBase <|-- PLCMock
    PLCBase <|-- PLCModbus

    class AbortController {
        Orquestra o ciclo\nde abort via FSM
    }
    class AbortMetrics {
        Coleta e calcula\ntempos do ciclo
    }
    class RedisStore {
        Persiste estado e\ngerencia locks distribuídos
    }
    class SSEPublisher {
        Distribui eventos\npara clientes SSE
    }

    AbortController *-- "1" AbortMetrics  : compõe
    AbortController "1" o-- "1" PLCBase   : injeta
    AbortController "1" o-- "1" RedisStore : injeta
    AbortController "1" o-- "1" SSEPublisher : injeta
    SSEPublisher "1" *-- "0..*" Queue      : gerencia
    RedisStore "1" o-- "1" Redis           : encapsula
```
