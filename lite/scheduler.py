"""Отложенный запуск анализа."""
import threading
import time
from datetime import datetime, timedelta


class DelayedRunner:
    def __init__(self):
        self.status = "idle"
        self.scheduled_at = None
        self._thread = None

    def schedule(self, delay_seconds, callback, label=""):
        if self._thread is not None and self._thread.is_alive():
            return False, "предыдущий запуск ещё активен"
        self.status = "scheduled"
        self.scheduled_at = datetime.now() + timedelta(seconds=delay_seconds)
        self._thread = threading.Thread(
            target=self._run, args=(delay_seconds, callback, label), daemon=True
        )
        self._thread.start()
        return True, self.scheduled_at

    def _run(self, delay, callback, label):
        time.sleep(delay)
        self.status = "running"
        print(f"\n[scheduler] ▶ {datetime.now().strftime('%H:%M:%S')} — запуск анализа {label}")
        try:
            callback()
        except Exception as e:
            self.status = "error"
            print(f"[scheduler] ✗ ошибка: {e}")