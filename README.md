# Huawei AX3 Pro / HarmonyOS Mesh+ Prometheus Exporter

[![Python 3.15](https://img.shields.io/badge/python-3.15-blue.svg)](https://www.python.org/downloads/)

## Description

Lightweight, pure-HTTP Prometheus exporter for Huawei routers (AX3 Pro / HarmonyOS Mesh+ with satellite nodes such as AX3S).
It authenticates directly via Huawei's native **SCRAM-SHA256** HTTP API (zero Selenium/PhantomJS overhead), collects LAN, WAN, Wi-Fi RSSI, and HarmonyOS Mesh+ topology metrics in a single thread-safe background loop, and optionally persists active-client metrics to ClickHouse.

## Features

- **Pure HTTP SCRAM-SHA256 Auth**: No browser, Selenium, or PhantomJS; automatic session/CSRF renewal with exponential backoff.
- **Native HarmonyOS Mesh+ Support**: Maps clients to primary and satellite nodes via `/api/device/topology`, tracks satellite online status and client counts per node, and exposes `/mesh-topology`.
- **Active-Client Focus**: Traffic and RSSI metrics are exported and stored only for active (`Active: true`) devices + WAN, while online/offline totals are tracked in dedicated gauges.
- **Counter-Reset Safe & Thread-Safe**: Producer-consumer in-memory snapshot with `max(0, delta)` protection against router reboots/reconnects.
- **Optional ClickHouse Persistence**: Activated only when `CH_HOST` is defined, preserving the `(timestamp, host, data)` schema with configurable TTL (default: `90` days).
- **Production WSGI & Slim Docker Image**: Runs on Waitress over `python:3.15-slim`.

## Configuration

| Variable | Required | Default | Description |
| :--- | :---: | :--- | :--- |
| `HUAWEI_HOST` | Yes | — | Router IP or hostname (e.g. `192.168.3.1`) |
| `HUAWEI_USER` | No | `admin` | Router admin username |
| `HUAWEI_PASSWORD` | Yes | — | Router admin password |
| `HUAWEI_TIMEOUT` | No | `10` | HTTP timeout in seconds per router request |
| `TIME_SLEEP` | No | `15` | Scrape interval in seconds |
| `RATE_IDLE_TIMEOUT_SECONDS` | No | `65` | Hold last valid LAN rate during router flush gaps before dropping to `0` |
| `HEALTH_MAX_AGE_SECONDS` | No | `max(TIME_SLEEP*3, 60)` | Max age of last valid scrape before `/health` returns `503` |
| `PORT` | No | `5000` | HTTP listen port |
| `WSGI_THREADS` | No | `8` | Waitress worker threads |
| `LOG_LEVEL` | No | `INFO` | Logging verbosity |
| `CH_HOST` | No | *(empty)* | ClickHouse host (leave unset to disable ClickHouse) |
| `CH_PORT` | No | `8123` | ClickHouse HTTP port |
| `CH_USER` | No | `admin` | ClickHouse username |
| `CH_PASS` | No | *(empty)* | ClickHouse password |
| `CH_DB` | No | `default` | ClickHouse database |
| `CH_TTL_DAYS` | No | `90` | Retention TTL in days for `network_metrics` |

## API Endpoints

- `GET /prometheus-metrics` (alias: `GET /metrics`): Prometheus text exposition (`0.0.4`) served from the latest in-memory snapshot.
- `GET /json-metrics`: Latest active-device and WAN metrics in JSON format.
- `GET /mesh-topology`: HarmonyOS Mesh+ hierarchy (primary node, satellites, online status, and connected clients per node).
- `GET /deviceinfo`: Sanitized router device information.
- `GET /health`: JSON health check based on freshness of the last successful scrape (`200` when fresh, `503` when stale or uninitialized).

## Exported Prometheus Metrics

- `huawei_network_traffic_rate{host, direction, unit="Kbps", mesh_node, interface}`
- `huawei_network_traffic_count{host, direction, unit="KBytes", mesh_node, interface}`
- `huawei_network_traffic_sum{host, direction, unit="KBytes", mesh_node, interface}`
- `huawei_device_rssi_dbm{host, mac, mesh_node, interface}`
- `huawei_device_signal_quality{host, mac, mesh_node, interface}`
- `huawei_device_link_rate_mbps{host, mac, mesh_node, interface}`
- `huawei_mesh_node_online{mesh_node, role, mac}`
- `huawei_mesh_node_clients{mesh_node, role}`
- `huawei_devices_online_total` / `huawei_devices_offline_total`
- `huawei_router_uptime_seconds{model, firmware}`
- `huawei_wan_status{access_type, connection_type}` / `huawei_wan_uptime_seconds`
- `huawei_exporter_scrape_success`, `huawei_exporter_last_scrape_timestamp_seconds`, `huawei_exporter_scrape_duration_seconds`

## Docker

```bash
docker build -t huawei-metrics .
docker run -d \
  -e HUAWEI_HOST=192.168.3.1 \
  -e HUAWEI_USER=admin \
  -e HUAWEI_PASSWORD=yourpassword \
  -p 5000:5000 \
  huawei-metrics
```

## Prometheus Configuration

```yaml
scrape_configs:
  - job_name: 'huawei-exporter'
    static_configs:
      - targets: ['huawei_metrics:5000']
    metrics_path: '/prometheus-metrics'
    scrape_interval: 15s
```

## License

MIT License - see the `LICENSE` file for details.
