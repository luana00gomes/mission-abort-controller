"""Publicador de eventos SSE (Server-Sent Events).

Usa filas thread-safe para distribuir eventos a clientes FastAPI conectados.
O AbortController (síncrono) chama publish(); o endpoint SSE (assíncrono)
lê da fila via asyncio.to_thread.
"""

import json
import queue
import threading
import time

from loguru import logger


class SSEPublisher:
    def __init__(self) -> None:
        self._subscribers: list[queue.Queue] = []
        self._lock = threading.Lock()

    def subscribe(self) -> queue.Queue:
        """Registra novo cliente e retorna sua fila dedicada de eventos."""
        q: queue.Queue = queue.Queue(maxsize=200)
        with self._lock:
            self._subscribers.append(q)
        logger.debug(f"[SSE] subscriber added (total={len(self._subscribers)})")
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            try:
                self._subscribers.remove(q)
            except ValueError:
                pass
        logger.debug(f"[SSE] subscriber removed (total={len(self._subscribers)})")

    def publish(self, event: dict) -> None:
        """Envia evento a todos os clientes conectados."""
        if "timestamp" not in event:
            event = {**event, "timestamp": time.time()}
        with self._lock:
            dead: list[queue.Queue] = []
            for q in self._subscribers:
                try:
                    q.put_nowait(event)
                except queue.Full:
                    dead.append(q)
            for q in dead:
                self._subscribers.remove(q)
        logger.debug(f"[SSE] published type={event.get('type')} to {len(self._subscribers)} clients")

    @property
    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subscribers)
