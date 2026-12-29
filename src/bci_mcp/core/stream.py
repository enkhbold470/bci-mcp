"""Stream: a single producer thread draining a Device into a ring buffer."""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

import numpy as np

from .device import Chunk, Device
from .ringbuffer import RingBuffer


class Stream:
    def __init__(self, device: Device, buffer_seconds: float = 10.0) -> None:
        self.device = device
        capacity = int(device.info.sample_rate * buffer_seconds)
        self.buffer = RingBuffer(device.info.channel_count, capacity)
        self._consumers: list[Callable[[Chunk], None]] = []
        self._thread: threading.Thread | None = None
        self._running = False
        self._ended = False
        self._lock = threading.Lock()

    @property
    def ended(self) -> bool:
        """True once the underlying device has finished and all chunks are buffered."""
        return self._ended

    def add_consumer(self, callback: Callable[[Chunk], None]) -> None:
        self._consumers.append(callback)

    def remove_consumer(self, callback: Callable[[Chunk], None]) -> None:
        if callback in self._consumers:
            self._consumers.remove(callback)

    def start(self) -> None:
        if self._running:
            return
        self.device.connect()
        self.device.start()
        self._ended = False
        self._running = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        chunk_samples = getattr(self.device, "chunk_samples", None)
        period = (chunk_samples / self.device.info.sample_rate) if chunk_samples else 0.01
        while self._running:
            chunk = self.device.read()
            if chunk is not None and chunk.data.shape[1] > 0:
                with self._lock:
                    self.buffer.write(chunk.data)
                for cb in self._consumers:
                    try:
                        cb(chunk)
                    except Exception:
                        logging.getLogger(__name__).exception("Consumer callback raised")
            if getattr(self.device, "ended", False):
                self._ended = True
                self._running = False
                break
            time.sleep(period)

    def latest(self, n: int) -> np.ndarray:
        with self._lock:
            return self.buffer.latest(n)

    def stop(self) -> None:
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=1.0)
        self.device.stop()
        self.device.disconnect()
