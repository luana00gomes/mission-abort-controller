"""Gerencia o estado e o lock de cada ciclo de aborto no Redis.

Chaves utilizadas:
  abort:{id}:state    → estado atual (string)
  abort:{id}:metrics  → métricas JSON do ciclo
  abort:{id}:lock     → lock NX para idempotência (evita aborto duplo)
"""

import json

from loguru import logger

from config import REDIS_STATE_TTL, REDIS_LOCK_TTL


class RedisStore:
    def __init__(self, client=None) -> None:
        if client is not None:
            self._r = client
        else:
            import redis as redis_lib
            from config import REDIS_HOST, REDIS_PORT, REDIS_DB
            self._r = redis_lib.Redis(
                host=REDIS_HOST,
                port=REDIS_PORT,
                db=REDIS_DB,
                decode_responses=True,
            )

    # ------------------------------------------------------------------
    # Estado
    # ------------------------------------------------------------------

    def set_state(self, abort_id: str, state: str) -> None:
        key = f"abort:{abort_id}:state"
        self._r.set(key, state, ex=REDIS_STATE_TTL)
        logger.debug(f"[Redis] {key} = {state}")

    def get_state(self, abort_id: str) -> str | None:
        return self._r.get(f"abort:{abort_id}:state")

    # ------------------------------------------------------------------
    # Métricas
    # ------------------------------------------------------------------

    def set_metrics(self, abort_id: str, metrics: dict) -> None:
        key = f"abort:{abort_id}:metrics"
        self._r.set(key, json.dumps(metrics, ensure_ascii=False), ex=REDIS_STATE_TTL)
        logger.debug(f"[Redis] {key} saved")

    def get_metrics(self, abort_id: str) -> dict | None:
        raw = self._r.get(f"abort:{abort_id}:metrics")
        return json.loads(raw) if raw else None

    # ------------------------------------------------------------------
    # Lock (idempotência de abortos concorrentes)
    # ------------------------------------------------------------------

    def acquire_lock(self, abort_id: str) -> bool:
        """Tenta adquirir lock exclusivo via SET NX.

        Retorna True se adquiriu (não havia lock), False se já existe.
        """
        key    = f"abort:{abort_id}:lock"
        result = self._r.set(key, "1", nx=True, ex=REDIS_LOCK_TTL)
        acquired = result is True
        logger.debug(f"[Redis] acquire_lock {key} → {acquired}")
        return acquired

    def release_lock(self, abort_id: str) -> None:
        self._r.delete(f"abort:{abort_id}:lock")
        logger.debug(f"[Redis] lock released for {abort_id}")

    # ------------------------------------------------------------------
    # Limpeza
    # ------------------------------------------------------------------

    def cleanup(self, abort_id: str) -> None:
        keys = [
            f"abort:{abort_id}:state",
            f"abort:{abort_id}:metrics",
            f"abort:{abort_id}:lock",
        ]
        for k in keys:
            self._r.delete(k)
        logger.debug(f"[Redis] cleaned up {abort_id}")
