"""Run the S3 pull on the interval chosen on the admin page."""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone

from app.formatting import as_utc
from app.mail.pull import get_setting, pull_once

log = logging.getLogger("mail.schedule")


class PullScheduler:
    def __init__(self, session_factory, settings, store_resolver):
        self.session_factory = session_factory
        self.settings = settings
        self.store_resolver = store_resolver
        self.wake = threading.Event()
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="mail-pull", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self.wake.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5)

    def request_pull(self) -> None:
        db = self.session_factory()
        try:
            row = get_setting(db)
            row.pull_requested = True
            row.next_pull_at = datetime.now(timezone.utc)
            db.commit()
        finally:
            db.close()
        self.wake.set()

    def nudge(self) -> None:
        self.wake.set()

    def _run(self) -> None:
        self.wake.wait(5)
        while not self._stop.is_set():
            triggered = self.wake.is_set()
            self.wake.clear()
            if triggered or self._due():
                self._safe_pull()
            if self._stop.is_set():
                return
            self.wake.wait(3)

    def _due(self) -> bool:
        db = self.session_factory()
        try:
            row = get_setting(db)
            if row.next_pull_at is None:
                return True
            return as_utc(row.next_pull_at) <= datetime.now(timezone.utc)
        finally:
            db.close()

    def _safe_pull(self) -> None:
        if not self._lock.acquire(blocking=False):
            return
        db = self.session_factory()
        try:
            pull_once(db, self.settings, self.store_resolver())
        except Exception:
            log.exception("scheduled pull failed")
        finally:
            db.close()
            self._lock.release()
