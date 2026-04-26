"""Coleta e calcula métricas de tempo do ciclo de aborto.

Métricas:
  t_reaction_ms   — tempo entre ABORT_REQUESTED e ABORTING (latência de reação)
  t_mitigation_ms — tempo gasto na fase MITIGATING
  t_abort_total_ms — tempo total de ABORTING até ABORTED
"""

from dataclasses import dataclass, field


@dataclass
class AbortMetrics:
    abort_id: str = ""

    # Timestamps internos (perf_counter, não exportados)
    t_start:            float = field(default=0.0, repr=False)
    t_abort_requested:  float = field(default=0.0, repr=False)
    t_abort_started:    float = field(default=0.0, repr=False)
    t_mitigation_start: float = field(default=0.0, repr=False)

    # Resultados calculados (ms)
    t_reaction_ms:    float = 0.0
    t_mitigation_ms:  float = 0.0
    t_abort_total_ms: float = 0.0

    def reset(self) -> None:
        self.t_start            = 0.0
        self.t_abort_requested  = 0.0
        self.t_abort_started    = 0.0
        self.t_mitigation_start = 0.0
        self.t_reaction_ms      = 0.0
        self.t_mitigation_ms    = 0.0
        self.t_abort_total_ms   = 0.0

    def to_dict(self) -> dict:
        return {
            "abort_id":         self.abort_id,
            "t_reaction_ms":    round(self.t_reaction_ms,    3),
            "t_mitigation_ms":  round(self.t_mitigation_ms,  3),
            "t_abort_total_ms": round(self.t_abort_total_ms, 3),
        }
