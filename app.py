import json
import logging
import os
import signal
import threading
import time
from typing import Any, Dict, Optional, Tuple

from flask import Flask, jsonify
from flask_cors import CORS

from service.ClickHouseDb import ClickHouseDb, is_clickhouse_enabled
from services.Huawei import HuaweiClient
from services.Metrics import MetricsCollector

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("huawei_metrics")


class MetricsState:
    """Thread-safe in-memory snapshot store shared between scrape worker and HTTP routes."""

    def __init__(self, clickhouse_enabled: bool = False):
        self._lock = threading.Lock()
        self._prometheus_text: Optional[str] = None
        self._json_metrics: Optional[Any] = None
        self._mesh_topology: Optional[Dict[str, Any]] = None
        self._deviceinfo: Optional[Dict[str, Any]] = None
        self._last_success_ts: Optional[float] = None
        self._last_attempt_ts: Optional[float] = None
        self._last_error: Optional[str] = None
        self._consecutive_errors: int = 0
        self._clickhouse_enabled: bool = clickhouse_enabled
        self._clickhouse_ok: Optional[bool] = None
        self._clickhouse_error: Optional[str] = None

    def update_success(
        self,
        snapshot: Dict[str, Any],
        ts: float,
        clickhouse_ok: Optional[bool] = None,
        clickhouse_error: Optional[str] = None,
    ) -> None:
        with self._lock:
            self._prometheus_text = snapshot["prometheus_text"]
            self._json_metrics = snapshot["json_metrics"]
            self._mesh_topology = snapshot["mesh_topology"]
            self._deviceinfo = snapshot["deviceinfo"]
            self._last_success_ts = ts
            self._last_attempt_ts = ts
            self._last_error = None
            self._consecutive_errors = 0
            if self._clickhouse_enabled:
                self._clickhouse_ok = clickhouse_ok
                self._clickhouse_error = clickhouse_error

    def record_error(self, error_msg: str, ts: float) -> None:
        with self._lock:
            self._last_attempt_ts = ts
            self._last_error = error_msg
            self._consecutive_errors += 1

    def get_prometheus(self, max_age_seconds: Optional[float] = None, now_ts: Optional[float] = None) -> Tuple[Optional[str], Optional[float], bool]:
        """Return (prometheus_text, last_success_ts, is_fresh)."""
        now = float(now_ts if now_ts is not None else time.time())
        with self._lock:
            if self._prometheus_text is None or self._last_success_ts is None:
                return None, None, False
            if max_age_seconds is not None and (now - self._last_success_ts) > max_age_seconds:
                return None, self._last_success_ts, False
            return self._prometheus_text, self._last_success_ts, True

    def get_json_metrics(self) -> Optional[Any]:
        with self._lock:
            return self._json_metrics

    def get_mesh_topology(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            return self._mesh_topology

    def get_deviceinfo(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            return self._deviceinfo

    def get_health(self, max_age_seconds: float, now_ts: Optional[float] = None) -> Dict[str, Any]:
        now = float(now_ts if now_ts is not None else time.time())
        with self._lock:
            if self._last_success_ts is None:
                healthy = False
                age: Optional[float] = None
            else:
                age = max(0.0, now - self._last_success_ts)
                healthy = age <= max_age_seconds

            return {
                "status": "ok" if healthy else "unhealthy",
                "healthy": healthy,
                "last_scrape_age_seconds": round(age, 2) if age is not None else None,
                "max_age_seconds": max_age_seconds,
                "consecutive_errors": self._consecutive_errors,
                "last_error": self._last_error,
                "clickhouse_enabled": self._clickhouse_enabled,
                "clickhouse_ok": self._clickhouse_ok,
                "clickhouse_error": self._clickhouse_error,
            }


class ScrapeWorker:
    """Single-thread producer loop with exponential backoff on errors."""

    def __init__(
        self,
        client: HuaweiClient,
        collector: MetricsCollector,
        state: MetricsState,
        clickhouse: Optional[ClickHouseDb] = None,
        interval_seconds: int = 15,
        max_backoff_seconds: int = 300,
        rate_poll_interval_seconds: float = 0.0,
    ):
        self.client = client
        self.collector = collector
        self.state = state
        self.clickhouse = clickhouse
        self.interval_seconds = max(1, int(interval_seconds))
        self.max_backoff_seconds = max(self.interval_seconds, int(max_backoff_seconds))
        self.rate_poll_interval_seconds = max(0.0, float(rate_poll_interval_seconds))
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def run_once(self) -> bool:
        start = time.monotonic()
        now_ts = time.time()
        try:
            raw_data = self.client.collect_all()
            duration = time.monotonic() - start
            snapshot = self.collector.process_scrape(raw_data, scrape_duration=duration, now_ts=now_ts)

            ch_ok: Optional[bool] = None
            ch_err: Optional[str] = None
            if self.clickhouse is not None and self.clickhouse.enabled:
                ch_ok = self.clickhouse.save_network_metrics(snapshot["clickhouse_rows"])
                ch_err = self.clickhouse.last_error

            self.state.update_success(snapshot, ts=now_ts, clickhouse_ok=ch_ok, clickhouse_error=ch_err)
            return True
        except Exception as exc:
            logger.error("Scrape failed: %s", exc)
            self.state.record_error(str(exc), ts=now_ts)
            return False

    def run_rate_poll_once(self) -> bool:
        """Execute a lightweight HostInfo + WAN poll to integrate sub-interval rates."""
        now_ts = time.time()
        try:
            fast = self.client.collect_fast_rates()
            self.collector.accumulate_rate_sample(
                hosts=fast.get("hosts") or [],
                wan=fast.get("wan"),
                now_ts=now_ts,
            )
            return True
        except Exception as exc:
            logger.warning("Sub-interval rate poll failed (will recover on next full scrape): %s", exc)
            return False

    def _compute_sleep(self, consecutive_errors: int) -> float:
        if consecutive_errors <= 0:
            return float(self.interval_seconds)
        backoff = self.interval_seconds * (2 ** min(consecutive_errors - 1, 4))
        return float(min(backoff, self.max_backoff_seconds))

    def _loop(self) -> None:
        errors = 0
        logger.info(
            "ScrapeWorker started (interval=%ss, rate_poll=%ss)",
            self.interval_seconds,
            self.rate_poll_interval_seconds,
        )
        while not self._stop_event.is_set():
            cycle_start = time.monotonic()
            ok = self.run_once()
            errors = 0 if ok else (errors + 1)
            wait_seconds = self._compute_sleep(errors)
            if errors > 0:
                logger.warning("Backoff after %d consecutive error(s): retrying in %.0fs", errors, wait_seconds)
                self._stop_event.wait(timeout=wait_seconds)
                continue

            if 0.0 < self.rate_poll_interval_seconds < wait_seconds:
                next_full = cycle_start + wait_seconds
                while not self._stop_event.is_set():
                    remaining = next_full - time.monotonic()
                    if remaining <= 0:
                        break
                    step_wait = min(self.rate_poll_interval_seconds, remaining)
                    if self._stop_event.wait(timeout=step_wait):
                        break
                    if (next_full - time.monotonic()) > 0.5:
                        self.run_rate_poll_once()
            else:
                self._stop_event.wait(timeout=wait_seconds)
        logger.info("ScrapeWorker stopped")

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="huawei-scraper", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)


def create_app(
    state: Optional[MetricsState] = None,
    health_max_age: Optional[float] = None,
) -> Flask:
    flask_app = Flask(__name__)
    CORS(flask_app)
    flask_app.config["CORS_HEADERS"] = "Content-Type"

    interval = int(os.getenv("TIME_SLEEP", "15"))
    max_age = float(
        health_max_age
        if health_max_age is not None
        else os.getenv("HEALTH_MAX_AGE_SECONDS", str(max(interval * 3, 60)))
    )
    metrics_state = state or MetricsState(clickhouse_enabled=is_clickhouse_enabled())

    @flask_app.route("/health")
    def health():
        info = metrics_state.get_health(max_age_seconds=max_age)
        status_code = 200 if info["healthy"] else 503
        return jsonify(info), status_code

    @flask_app.route("/prometheus-metrics")
    @flask_app.route("/metrics")
    def get_prometheus_metrics():
        text, last_ts, is_fresh = metrics_state.get_prometheus(max_age_seconds=max_age)
        if not is_fresh or text is None:
            lines = [
                "# HELP huawei_exporter_scrape_success Whether the last router scrape succeeded (1=yes, 0=no)",
                "# TYPE huawei_exporter_scrape_success gauge",
                "huawei_exporter_scrape_success 0",
            ]
            if last_ts is not None:
                lines.extend(
                    [
                        "# HELP huawei_exporter_last_scrape_timestamp_seconds Unix timestamp of the last successful scrape",
                        "# TYPE huawei_exporter_last_scrape_timestamp_seconds gauge",
                        f"huawei_exporter_last_scrape_timestamp_seconds {last_ts:.3f}",
                    ]
                )
            return (
                "\n".join(lines) + "\n",
                503,
                {"Content-Type": "text/plain; version=0.0.4; charset=utf-8"},
            )
        return text, 200, {"Content-Type": "text/plain; version=0.0.4; charset=utf-8"}

    @flask_app.route("/json-metrics")
    def metrics_json():
        data = metrics_state.get_json_metrics()
        if data is None:
            return jsonify({"error": "No valid scrape collected yet"}), 503
        return flask_app.response_class(
            response=json.dumps(data, ensure_ascii=False),
            status=200,
            mimetype="application/json",
        )

    @flask_app.route("/mesh-topology")
    def mesh_topology():
        data = metrics_state.get_mesh_topology()
        if data is None:
            return jsonify({"error": "No valid scrape collected yet"}), 503
        return flask_app.response_class(
            response=json.dumps(data, ensure_ascii=False),
            status=200,
            mimetype="application/json",
        )

    @flask_app.route("/deviceinfo")
    def deviceinfo():
        data = metrics_state.get_deviceinfo()
        if data is None:
            return jsonify({"error": "No valid scrape collected yet"}), 503
        return flask_app.response_class(
            response=json.dumps(data, ensure_ascii=False),
            status=200,
            mimetype="application/json",
        )

    return flask_app


def main() -> None:
    interval = int(os.getenv("TIME_SLEEP", "15"))
    rate_poll_interval = float(os.getenv("RATE_POLL_INTERVAL_SECONDS", "3"))
    port = int(os.getenv("PORT", "5000"))
    wsgi_threads = int(os.getenv("WSGI_THREADS", "8"))
    debug_mode = os.getenv("DEBUG", "0") == "1"

    ch_enabled = is_clickhouse_enabled()
    clickhouse = ClickHouseDb() if ch_enabled else None
    if not ch_enabled:
        logger.info("CH_HOST not set; running in Prometheus-only mode (ClickHouse disabled)")

    client = HuaweiClient()
    collector = MetricsCollector()
    state = MetricsState(clickhouse_enabled=ch_enabled)
    worker = ScrapeWorker(
        client=client,
        collector=collector,
        state=state,
        clickhouse=clickhouse,
        interval_seconds=interval,
        rate_poll_interval_seconds=rate_poll_interval,
    )
    worker.start()

    flask_app = create_app(state=state)

    def _handle_signal(signum, _frame):
        logger.info("Received signal %s; stopping worker", signum)
        worker.stop()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    if debug_mode:
        flask_app.run(host="0.0.0.0", port=port, debug=False)
    else:
        from waitress import serve

        logger.info("Starting Waitress WSGI server on 0.0.0.0:%d (threads=%d)", port, wsgi_threads)
        serve(flask_app, host="0.0.0.0", port=port, threads=wsgi_threads)


if __name__ == "__main__":
    main()
