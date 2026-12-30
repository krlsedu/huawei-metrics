**English** | [Português (Brasil)](README.pt-BR.md)

# Huawei Metrics — Prometheus Exporter (AX3 Pro & HarmonyOS Mesh+)

[![CI](https://github.com/krlsedu/huawei-metrics/actions/workflows/ci.yml/badge.svg)](https://github.com/krlsedu/huawei-metrics/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11%2B%20%7C%203.15-blue.svg)](https://www.python.org/)
[![Docker Hub](https://img.shields.io/badge/Docker%20Hub-krlsedu%2Fhuawei--metrics-2496ED?logo=docker&logoColor=white)](https://hub.docker.com/r/krlsedu/huawei-metrics)

Lightweight, pure-HTTP Prometheus exporter for Huawei routers (**AX3 Pro** and **HarmonyOS Mesh+** networks with satellite nodes such as **AX3S**). It authenticates natively via Huawei's **SCRAM-SHA256** HTTP API (zero Selenium/PhantomJS/browser overhead), collects LAN/WAN throughput, Wi-Fi RSSI, signal quality, PHY link rate, and Mesh topology in a single thread-safe background loop, exposes `/prometheus-metrics` (and `/metrics`) via Waitress WSGI, and optionally persists historical snapshots to **ClickHouse**.

---

## Architecture

```mermaid
flowchart LR
    R["Huawei Primary Router<br/>(AX3 Pro / HarmonyOS Mesh+)<br/>+ Mesh Satellites (e.g. AX3S)"] --> HC["HuaweiClient<br/>Pure HTTP SCRAM-SHA256<br/>Auto CSRF/Session Renewal"]
    HC --> SW["ScrapeWorker<br/>Single Background Thread<br/>Exponential Backoff"]
    SW --> MC["MetricsCollector<br/>Active Filter, Mesh Topology<br/>Counter-Reset & 30s Flush Smoothing"]
    MC --> MS["MetricsState<br/>Thread-Safe In-Memory Snapshot<br/>Stale Guard (HTTP 503)"]
    MC -.->|"Optional (if CH_HOST set)"| CH["ClickHouseDb<br/>network_metrics + TTL"]
    MS --> API["Waitress WSGI HTTP API<br/>/prometheus-metrics, /metrics<br/>/json-metrics, /mesh-topology<br/>/deviceinfo, /health"]
    API --> PROM["Prometheus"]
    PROM --> GRAF["Grafana Dashboards<br/>(EN & PT-BR)"]
    CH -.-> GRAF
```

---

## Key Features

- **Pure HTTP SCRAM-SHA256 Authentication (Zero Browser):** Authenticates directly against `/api/system/user_login_nonce` and `/api/system/user_login_proof` with `requests.Session` (Huawei inverted HMAC order with RFC 5802 fallback), automatic session/CSRF renewal on `401`/`403`/`404` or HTML redirects, and immediate lockout protection when `wait_time` is returned.
- **Native HarmonyOS Mesh+ Topology & Roaming Visibility:** Correlates `/api/device/topology` with `/api/system/HostInfo` to map every active client to its current Mesh node (`mesh_node`), tracks satellite online status and client counts, and exposes the full hierarchy at `GET /mesh-topology`.
- **Wi-Fi Signal & PHY Link Rate Metrics:** Exports `huawei_device_rssi_dbm` (with automatic `rssi - 100` fallback for Mesh satellites reporting `staRssi: 0`), `huawei_device_signal_quality` (`0–100`), and `huawei_device_link_rate_mbps`.
- **30s Router Flush Smoothing & Counter-Reset Safety:** Smooths the ~30s batch flush cycle of Huawei AX3 Pro LAN counters by anchoring timestamps to the last counter change and holding the last valid rate up to `RATE_IDLE_TIMEOUT_SECONDS` (default `65s`) without double-counting interval bytes, while `max(0, delta)` prevents negative spikes on router reboots or client reconnects.
- **Thread-Safe Producer-Consumer & Freshness Guard:** Only the background `ScrapeWorker` queries the router. HTTP routes serve cached snapshots instantaneously and return `503` (with `huawei_exporter_scrape_success 0`) if the snapshot becomes stale (`> HEALTH_MAX_AGE_SECONDS`).
- **Active-Client Focus:** Traffic and RSSI series are emitted only for active (`Active: true`) clients + `Wan`, keeping Prometheus cardinality lean while still reporting totals via `huawei_devices_online_total` and `huawei_devices_offline_total`.
- **Optional ClickHouse Persistence:** 100% optional and enabled only when `CH_HOST` is set, preserving the `(timestamp, host, data)` table schema with configurable retention TTL (`CH_TTL_DAYS=90`).
- **Production-Ready Slim Image:** Waitress WSGI over `python:3.15-slim` with strict whitelist `.dockerignore`.

---

## Tested Models & Compatibility

| Role | Tested Model / Firmware | Notes |
| :--- | :--- | :--- |
| **Primary Router** | Huawei WiFi AX3 Pro (HarmonyOS 3.0.3 / HiLink) | Full support: LAN/WAN traffic, Wi-Fi RSSI, link rate, deviceinfo, WAN status, Mesh topology. |
| **Mesh Satellite** | Huawei WiFi AX3S / HarmonyOS Mesh+ satellites | Connected clients appear in topology with `mesh_node`, `interface`, `rssi_dbm`, `signal_quality`, `link_rate_mbps`, and live WAN traffic integrated from `UpRate`/`DownRate`. *(See Mesh firmware note below.)* |

> **Huawei HarmonyOS Mesh+ Traffic Accounting Limitation (LAN-to-LAN vs. Internet/WAN):**
> On HarmonyOS 3.0.3 (AX3 Pro + Mesh satellites), cumulative `TxKBytes`/`RxKBytes` counters freeze for clients connected to a satellite node, while live `UpRate`/`DownRate` (KB/s) on `/api/system/HostInfo` only measure **Internet (WAN) traffic crossing NAT**. As a result, any strictly local **LAN-to-LAN (Layer 2)** traffic on a satellite — such as NAS/SMB file transfers, local backups, or local media/video streams, **regardless of protocol** — is not reported by the router firmware.
>
> | Metric Family | Primary Router Clients | Mesh Satellite Clients | What It Measures |
> | :--- | :--- | :--- | :--- |
> | `huawei_network_traffic_*` | Exact `TxKBytes`/`RxKBytes` (**LAN↔LAN + WAN**, IPv4 & IPv6) | Integrated `UpRate`/`DownRate` (**WAN only**) | Maximum total visibility per node; local LAN-to-LAN traffic is only reported on the primary router. |
> | `huawei_client_wan_traffic_*` | Integrated `UpRate`/`DownRate` (**WAN only**) | Integrated `UpRate`/`DownRate` (**WAN only**) | Uniform Internet-only comparison across all Mesh nodes (excludes local LAN-to-LAN on every node; subject to the firmware's `1 KB/s` integer floor and IPv6 reporting quirks). |
>
> See the Wiki ([Mesh Support & Router Quirks](https://github.com/krlsedu/huawei-metrics/wiki/Mesh-Support-and-Router-Quirks#4-mesh-satellite-traffic-accounting-lan-to-lan-vs-wan)) for full technical details.

Other Huawei HarmonyOS / HiLink routers exposing `/api/system/user_login_nonce`, `/api/system/user_login_proof`, `/api/system/HostInfo`, and `/api/ntwk/wan?type=active` are expected to work as well. Optional endpoints (`/api/device/topology`, `/api/ntwk/wandetect`, `/api/system/deviceinfo`) degrade gracefully if unsupported.

---

## Quick Start (Docker Compose)

Plug-and-play standalone setup using the public Docker Hub image (Prometheus-only mode, no ClickHouse required):

```yaml
services:
  huawei_metrics:
    image: krlsedu/huawei-metrics:latest
    container_name: huawei_metrics
    restart: unless-stopped
    ports:
      - "5000:5000"
    environment:
      HUAWEI_HOST: 192.168.3.1
      HUAWEI_USER: admin
      HUAWEI_PASSWORD: changeme
      TIME_SLEEP: 15
      # Optional: uncomment CH_HOST to enable ClickHouse persistence
      # CH_HOST: clickhouse
      # CH_PORT: 8123
      # CH_USER: admin
      # CH_PASS: changeme
      # CH_DB: default
      # CH_TTL_DAYS: 90
    healthcheck:
      test: ["CMD-SHELL", "python -c \"import urllib.request; urllib.request.urlopen('http://localhost:5000/health', timeout=5)\""]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 20s
```

Start the exporter:

```bash
docker compose up -d
```

For local development, the repository's root [`docker-compose.yml`](docker-compose.yml) includes `build: .` alongside the public image tag (`docker compose up --build`).

> See [`.env.example`](.env.example) for all available environment variables and [`SECURITY.md`](SECURITY.md) for deployment hardening recommendations.

---

## Configuration

| Variable | Required | Default | Description |
| :--- | :---: | :--- | :--- |
| `HUAWEI_HOST` | Yes | — | Router IP or base URL (e.g. `192.168.3.1` or `http://192.168.3.1`). |
| `HUAWEI_USER` | No | `admin` | Router admin username. |
| `HUAWEI_PASSWORD` | Yes | — | Router admin password. |
| `HUAWEI_TIMEOUT` | No | `10` | HTTP timeout in seconds per router request. |
| `TIME_SLEEP` | No | `15` | Full scrape and persistence interval in seconds. |
| `RATE_POLL_INTERVAL_SECONDS` | No | `3` | Sub-interval lightweight poll (seconds) for high-resolution WAN & Mesh satellite `UpRate`/`DownRate` integration between full scrapes (`0` disables). |
| `MAX_VALID_RATE_MBPS` | No | `1000` | Physical link ceiling in Mbps used to discard implausible instant-rate spikes (e.g. Huawei firmware `uint32` wraparound at `16.77 Gbps`); set `0` to disable. |
| `RATE_IDLE_TIMEOUT_SECONDS` | No | `65` | Time in seconds to hold the last valid LAN rate between ~30s router counter flushes before dropping to `0`. |
| `HEALTH_MAX_AGE_SECONDS` | No | `max(TIME_SLEEP*3, 60)` | Max snapshot age in seconds before `/health` and `/prometheus-metrics` return `503`. |
| `PORT` | No | `5000` | HTTP listen port. |
| `WSGI_THREADS` | No | `8` | Waitress WSGI worker thread count. |
| `LOG_LEVEL` | No | `INFO` | Python logging level (`DEBUG`, `INFO`, `WARNING`, `ERROR`). |
| `DEBUG` | No | `0` | Set `1` to run Flask's development server instead of Waitress. |
| `CH_HOST` | No | *(empty)* | ClickHouse host. Leave empty to disable ClickHouse (Prometheus-only mode). |
| `CH_PORT` | No | `8123` | ClickHouse HTTP port. |
| `CH_USER` | No | `admin` | ClickHouse username. |
| `CH_PASS` | No | *(empty)* | ClickHouse password. |
| `CH_DB` | No | `default` | ClickHouse database name. |
| `CH_TTL_DAYS` | No | `90` | Retention TTL in days for the `network_metrics` table (min `1`). |

---

## HTTP API Endpoints

| Endpoint | Method | Description |
| :--- | :---: | :--- |
| `/prometheus-metrics` | `GET` | Prometheus text exposition (`0.0.4`) served from the latest fresh snapshot (`503` with `huawei_exporter_scrape_success 0` when stale/uninitialized). |
| `/metrics` | `GET` | Standard Prometheus alias for `/prometheus-metrics`. |
| `/json-metrics` | `GET` | Latest active-device and `Wan` metrics in JSON format. |
| `/mesh-topology` | `GET` | HarmonyOS Mesh+ hierarchy: primary node, satellites, online status, backhaul interface/RSSI, and connected clients per node. |
| `/deviceinfo` | `GET` | Sanitized router device metadata (`csrf_param` and `csrf_token` stripped). |
| `/health` | `GET` | Freshness health check (`200` when fresh, `503` when stale or failing) including scrape age, consecutive errors, and ClickHouse status. |

---

## Exported Prometheus Metrics

| Metric | Type | Labels | Description |
| :--- | :---: | :--- | :--- |
| `huawei_network_traffic_rate` | Gauge | `host`, `direction`, `unit="Kbps"`, `mesh_node`, `interface` | Active device and WAN throughput rate in Kbps (`tx` / `rx`). |
| `huawei_network_traffic_count` | Gauge | `host`, `direction`, `unit="KBytes"`, `mesh_node`, `interface` | Traffic transferred during the last scrape delta in KBytes. |
| `huawei_network_traffic_sum` | Counter | `host`, `direction`, `unit="KBytes"`, `mesh_node`, `interface` | Total accumulated traffic in KBytes. |
| `huawei_client_wan_traffic_rate` | Gauge | `host`, `direction`, `unit="Kbps"`, `mesh_node`, `interface` | Uniform per-client WAN-only throughput rate in Kbps across all Mesh nodes (excludes local LAN-to-LAN traffic). |
| `huawei_client_wan_traffic_count` | Gauge | `host`, `direction`, `unit="KBytes"`, `mesh_node`, `interface` | Uniform per-client WAN-only traffic transferred during the last scrape interval in KBytes. |
| `huawei_client_wan_traffic_sum` | Counter | `host`, `direction`, `unit="KBytes"`, `mesh_node`, `interface` | Uniform per-client WAN-only accumulated traffic in KBytes (monotonic across Mesh roaming). |
| `huawei_device_rssi_dbm` | Gauge | `host`, `mac`, `mesh_node`, `interface` | Wi-Fi RSSI in dBm for active wireless clients. |
| `huawei_device_signal_quality` | Gauge | `host`, `mac`, `mesh_node`, `interface` | Wi-Fi signal quality (`0–100`) for active wireless clients. |
| `huawei_device_link_rate_mbps` | Gauge | `host`, `mac`, `mesh_node`, `interface` | Negotiated Wi-Fi PHY link rate in Mbps. |
| `huawei_mesh_node_online` | Gauge | `mesh_node`, `role`, `mac` | Mesh node online status (`1=online`, `0=offline`). |
| `huawei_mesh_node_clients` | Gauge | `mesh_node`, `role` | Active clients connected to each Mesh node. |
| `huawei_devices_online_total` | Gauge | — | Total active (online) devices reported by the router. |
| `huawei_devices_offline_total` | Gauge | — | Total inactive (offline) devices known by the router. |
| `huawei_devices_guest_online_total` | Gauge | — | Total active devices connected to the guest Wi-Fi network. |
| `huawei_router_uptime_seconds` | Gauge | `model`, `firmware` | Primary router uptime in seconds. |
| `huawei_mesh_node_uptime_seconds` | Gauge | `mesh_node`, `role`, `model`, `firmware` | Uptime in seconds for every discovered Mesh node (primary + satellites). |
| `huawei_router_cpu_usage_percent` | Gauge | `mesh_node`, `role`, `is_main`, `subsystem` | Router CPU usage percentage (`0–100`) per discovered Mesh node and ASCII subsystem (`total`, `system`, `wifi`, `dns`, `hilink`, `smarthome`, `webservice`, `sntp`). |
| `huawei_router_memory_usage_percent` | Gauge | `mesh_node`, `role`, `is_main`, `subsystem` | Router memory usage percentage (`0–100`) per discovered Mesh node and ASCII subsystem *(official HarmonyOS firmware exposes CPU/memory `%` only — no temperature sensors)*. |
| `huawei_eth_port_status` | Gauge | `mesh_node`, `role`, `port` | Physical Ethernet port link status per Mesh node (`1=up`, `0=down`). |
| `huawei_eth_port_speed_mbps` | Gauge | `mesh_node`, `role`, `port` | Negotiated Ethernet port speed in Mbps per Mesh node (`0`, `100`, `1000`). |
| `huawei_wifi_radio_enabled` | Gauge | `mesh_node`, `role`, `band` | Wi-Fi radio state per Mesh node and band (`1=enabled`, `0=disabled`). |
| `huawei_wifi_radio_channel` | Gauge | `mesh_node`, `role`, `band`, `bandwidth` | Active Wi-Fi channel per Mesh node and band (`2.4GHz` / `5GHz`). |
| `huawei_wifi_radio_bandwidth_mhz` | Gauge | `mesh_node`, `role`, `band` | Maximum negotiated Wi-Fi channel width in MHz (`20`, `40`, `80`, `160`). |
| `huawei_wifi_radio_tx_power_percent` | Gauge | `mesh_node`, `role`, `band` | Wi-Fi radio transmit power percentage (`0–100`). |
| `huawei_router_firmware_update_available` | Gauge | `mesh_node`, `role`, `current_version`, `latest_version` | Whether a newer firmware version is available (`1=yes`, `0=no`, cached per `FIRMWARE_CHECK_INTERVAL_SECONDS`). |
| `huawei_wan_status` | Gauge | `access_type`, `connection_type` | WAN link connectivity status (`1=connected`, `0=disconnected`). |
| `huawei_wan_ipv6_status` | Gauge | `addressing_type` | WAN IPv6 connectivity status (`1=connected`, `0=disconnected`). |
| `huawei_wan_uptime_seconds` | Gauge | — | WAN connection uptime in seconds. |
| `huawei_exporter_scrape_success` | Gauge | — | Whether the last router scrape succeeded (`1=yes`, `0=no`). |
| `huawei_exporter_last_scrape_timestamp_seconds` | Gauge | — | Unix timestamp of the last successful scrape. |
| `huawei_exporter_scrape_duration_seconds` | Gauge | — | Duration of the last router scrape in seconds. |

### Prometheus Scrape Configuration

```yaml
scrape_configs:
  - job_name: "huawei-metrics"
    scrape_interval: 15s
    metrics_path: "/prometheus-metrics"
    static_configs:
      - targets: ["huawei_metrics:5000"]
```

---

## Grafana Dashboards (EN & PT-BR)

Ready-to-import, datasource-templated dashboards are available under [`grafana/`](grafana/):

| Datasource | English | Português (Brasil) | Highlights |
| :--- | :--- | :--- | :--- |
| **Prometheus** | [`dashboard_huawei_prometheus_en.json`](grafana/dashboard_huawei_prometheus_en.json) | [`dashboard_huawei_prometheus_pt-BR.json`](grafana/dashboard_huawei_prometheus_pt-BR.json) | 49 panels: WAN/IPv6/router status, unified top CPU & Memory (`%`) history + gauges across all Mesh nodes, Mesh node health & uptime, physical Ethernet ports (`1000/100 Mbps`), Wi-Fi radio channels/width/power, firmware status, guest clients, total network & Internet WAN speed, per-device speed graphs (by node/band and aggregated by device only), dedicated uniform per-client Internet-only (WAN) traffic section, RSSI & PHY link rate, Top 10 & full per-device aggregated rankings, traffic by band, and Mesh roaming table. |
| **ClickHouse** *(optional)* | [`dashboard_huawei_clickhouse_en.json`](grafana/dashboard_huawei_clickhouse_en.json) | [`dashboard_huawei_clickhouse_pt-BR.json`](grafana/dashboard_huawei_clickhouse_pt-BR.json) | 42 panels: unified top CPU & Memory (`%`) history + gauges across all Mesh nodes, Mesh uptime, IPv6/guest/firmware stats, physical Ethernet ports & Wi-Fi radio channels, historical total network & Internet WAN speed, per-device speed graphs (by band and aggregated by device only), dedicated uniform per-client Internet-only (WAN) traffic section, active Mesh inventory table, RSSI history, Top 10 & full per-device aggregated rankings, traffic by band, and exact Mesh roaming transitions. |

Import via **Grafana -> Dashboards -> New -> Import**, upload the JSON file, and choose your Prometheus (or ClickHouse) datasource in the top variable selector.

---

## Offline Unit Tests

```bash
python -B -m unittest discover -s tests -v
```

---

## Documentation (GitHub Wiki)

Extended guides are available on the **[huawei-metrics Wiki](https://github.com/krlsedu/huawei-metrics/wiki)**:
- [Architecture](https://github.com/krlsedu/huawei-metrics/wiki/Architecture) · [Installation & Configuration](https://github.com/krlsedu/huawei-metrics/wiki/Installation-and-Configuration)
- [Prometheus Metrics & API](https://github.com/krlsedu/huawei-metrics/wiki/Prometheus-Metrics-and-API) · [Mesh Support & Router Quirks](https://github.com/krlsedu/huawei-metrics/wiki/Mesh-Support-and-Router-Quirks)
- [ClickHouse & Grafana](https://github.com/krlsedu/huawei-metrics/wiki/ClickHouse-and-Grafana) · [Troubleshooting](https://github.com/krlsedu/huawei-metrics/wiki/Troubleshooting)

---

## Community & Governance

- [GitHub Wiki](https://github.com/krlsedu/huawei-metrics/wiki)
- [Contributing Guide](CONTRIBUTING.md)
- [Code of Conduct](CODE_OF_CONDUCT.md)
- [Security Policy](SECURITY.md)
- [MIT License](LICENSE)
