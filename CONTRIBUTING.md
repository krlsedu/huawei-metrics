# Contributing to huawei-metrics

Thank you for your interest in contributing to **huawei-metrics**!

## Development Setup

### Prerequisites
- Python **3.11+** (production container runs **Python 3.15**)
- Git

### Local Environment
```bash
git clone https://github.com/krlsedu/huawei-metrics.git
cd huawei-metrics
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### Running Offline Tests
All unit tests are strictly offline (using mocks for the Huawei router HTTP API, SCRAM-SHA256 handshakes, and optional ClickHouse connections):

```bash
python -B -m unittest discover -s tests -v
```

> **Note:** Make sure all existing and new tests pass before opening a pull request.

## Architecture Overview & Core Invariants

Before making structural changes, please respect the project's core invariants:

- **Pure HTTP SCRAM-SHA256 (`services/Huawei.py`):** Never introduce Selenium, PhantomJS, Playwright, or any headless browser. All router communication uses `requests.Session` + SCRAM-SHA256 with automatic session/CSRF renewal (`401`/`403`/`404`) and lockout-safe error handling.
- **Thread-Safe Producer-Consumer (`app.py`):** Only the single background `ScrapeWorker` thread talks to the router and updates `MetricsState` under `threading.Lock`. HTTP endpoints (`/prometheus-metrics`, `/metrics`, `/json-metrics`, `/mesh-topology`, `/deviceinfo`, `/health`) only read the latest in-memory snapshot and return `503` when the snapshot is stale.
- **Backward-Compatible Metrics & Smoothing (`services/Metrics.py`):** Preserve `huawei_network_traffic_{rate,count,sum}` metric names (with `mesh_node` and `interface` labels), active-client filtering (`Active: true` + `Wan`), counter-reset protection (`max(0, delta)`), and 30s router flush smoothing (`RATE_IDLE_TIMEOUT_SECONDS`).
- **Optional ClickHouse Persistence (`service/ClickHouseDb.py`):** ClickHouse must remain 100% optional (active only when `CH_HOST` is set) and preserve the `(timestamp, host, data)` schema with configurable TTL (`CH_TTL_DAYS`).

## Pull Request & Commit Guidelines

- Keep changes focused and minimal (KISS).
- Add regression tests for bug fixes and behavioral tests for new router quirks, parsers, or metrics.
- Never include real router passwords, private/Tailscale IPs, real MAC addresses, or `.env` files.
- Keep documentation synchronized whenever you change environment variables, HTTP endpoints, Prometheus metrics, ClickHouse schema, or Grafana dashboards (`README.md`, `README.pt-BR.md`, `.env.example`, and `grafana/`).
- Keep `.dockerignore` strictly whitelisted to runtime files only.
