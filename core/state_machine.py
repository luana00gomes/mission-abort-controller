"""Define os estados e transições da máquina de aborto.

Usado pelo AbortController para configurar a Machine (transitions).

Diagrama de estados:
    IDLE ──start──► RUNNING ──request_abort──► ABORT_REQUESTED
                                                      │
                                               execute_abort
                                                      │
                                                  ABORTING
                                                      │
                                                  mitigate
                                                      │
                                                MITIGATING
                                                      │
                                                reset_flags
                                                      │
                                                 RESETTING
                                                      │
                                                  complete
                                                      │
                                                  ABORTED ──recover──► IDLE

    Qualquer estado (exceto IDLE/ABORTED/ERROR) ──fault──► ERROR
"""

STATES = [
    "IDLE",
    "RUNNING",
    "ABORT_REQUESTED",
    "ABORTING",
    "MITIGATING",
    "RESETTING",
    "ABORTED",
    "ERROR",
]

TRANSITIONS = [
    {
        "trigger": "start",
        "source":  "IDLE",
        "dest":    "RUNNING",
        "conditions": ["_can_start"],
    },
    {
        "trigger": "request_abort",
        "source":  "RUNNING",
        "dest":    "ABORT_REQUESTED",
    },
    {
        "trigger": "execute_abort",
        "source":  "ABORT_REQUESTED",
        "dest":    "ABORTING",
        "conditions": ["_no_concurrent_abort"],
    },
    {
        "trigger": "mitigate",
        "source":  "ABORTING",
        "dest":    "MITIGATING",
    },
    {
        "trigger": "reset_flags",
        "source":  "MITIGATING",
        "dest":    "RESETTING",
    },
    {
        "trigger": "complete",
        "source":  "RESETTING",
        "dest":    "ABORTED",
    },
    {
        "trigger": "recover",
        "source":  "ABORTED",
        "dest":    "IDLE",
    },
    {
        "trigger": "fault",
        "source":  ["RUNNING", "ABORT_REQUESTED", "ABORTING", "MITIGATING", "RESETTING"],
        "dest":    "ERROR",
    },
]
