"""Ejecución del flujo en segundo plano con debounce y descarte de resultados obsoletos."""

from __future__ import annotations

import copy
import threading
import time
import traceback

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal

from softradar.core.model import Radargram
from softradar.processing.bandpass import amplitude_spectrum
from softradar.processing.flow import Cancelled, Flow, FlowRunner


class _Signals(QObject):
    done = Signal(int, object, object, float)  # job, Radargram, (freq, amp_db), segundos
    failed = Signal(int, str)


class _Job(QRunnable):
    def __init__(self, job_id, runner, source, flow, cancel, signals) -> None:
        super().__init__()
        self.job_id, self.runner, self.source, self.flow = job_id, runner, source, flow
        self.cancel, self.signals = cancel, signals

    def run(self) -> None:
        t = time.perf_counter()
        try:
            out = self.runner.run(self.source, self.flow, cancel=self.cancel)
            spec = None if out.is_depth else amplitude_spectrum(out.data, out.dt_ns)
            self.signals.done.emit(self.job_id, out, spec, time.perf_counter() - t)
        except Cancelled:
            pass
        except Exception as exc:  # noqa: BLE001 — se informa al usuario
            traceback.print_exc()
            self.signals.failed.emit(self.job_id, str(exc))


class ProcessingController(QObject):
    resultReady = Signal(object, object, float)  # Radargram, espectro, segundos
    failed = Signal(str)
    busy = Signal(bool)

    def __init__(self, parent=None, debounce_ms: int = 150) -> None:
        super().__init__(parent)
        self.runner = FlowRunner()
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.signals = _Signals()
        self.signals.done.connect(self._on_done)
        self.signals.failed.connect(self._on_failed)
        self._job = 0
        self._cancel: threading.Event | None = None
        self._pending: tuple[Radargram, Flow] | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(debounce_ms)
        self._timer.timeout.connect(self._launch)

    def request(self, source: Radargram, flow: Flow, immediate: bool = False) -> None:
        self._pending = (source, copy.deepcopy(flow))
        if immediate:
            self._timer.stop()
            self._launch()
        else:
            self._timer.start()

    def _launch(self) -> None:
        if self._pending is None:
            return
        source, flow = self._pending
        self._pending = None
        if self._cancel is not None:
            self._cancel.set()
        self._cancel = threading.Event()
        self._job += 1
        self.busy.emit(True)
        self.pool.start(_Job(self._job, self.runner, source, flow, self._cancel, self.signals))

    def _on_done(self, job_id: int, rg, spec, secs: float) -> None:
        if job_id != self._job:
            return
        self.busy.emit(False)
        self.resultReady.emit(rg, spec, secs)

    def _on_failed(self, job_id: int, msg: str) -> None:
        if job_id != self._job:
            return
        self.busy.emit(False)
        self.failed.emit(msg)

    def wait(self) -> None:
        self.pool.waitForDone()
