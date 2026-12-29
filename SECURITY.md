# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability in **huawei-metrics**, please report it responsibly instead of opening a public issue:

- **Email:** `krlsedu@gmail.com`
- **GitHub Security Advisories:** Use the repository's *Security -> Advisories* tab.

Please include:
- A clear description of the issue and affected component(s)
- Steps to reproduce or proof of concept
- Potential impact and any suggested mitigation

## Deployment Hardening Recommendations

### 1. Protect Router & ClickHouse Credentials
- Never commit `.env` files, real router passwords (`HUAWEI_PASSWORD`), or ClickHouse credentials (`CH_PASS`) to version control.
- Use Docker secrets, environment injection from your orchestrator, or a local `.env` file excluded by `.gitignore`.

### 2. Restrict HTTP Exposure of the Exporter
- **Never** expose port `5000` directly to the public internet without authentication and TLS.
- Endpoints such as `/prometheus-metrics`, `/json-metrics`, `/mesh-topology`, and `/deviceinfo` expose local network hostnames, LAN IP addresses, MAC addresses, and router firmware details.
- Keep `huawei-metrics` inside a private Docker/LAN network reachable only by Prometheus and trusted internal tools.

### 3. Router Login Lockout Protection
- Huawei HarmonyOS/HiLink routers temporarily lock out authentication after repeated failed SCRAM-SHA256 login attempts.
- `HuaweiClient` automatically detects `wait_time` responses and stops retrying immediately, while `ScrapeWorker` applies exponential backoff up to `300s`. Double-check `HUAWEI_USER` and `HUAWEI_PASSWORD` before starting the container.
- Note that `/deviceinfo` automatically strips `csrf_param` and `csrf_token` from router responses before caching/exposing them.

### 4. Minimal Runtime Docker Image
- `.dockerignore` uses a strict runtime whitelist (`*` + explicit `!` entries) so repository governance files, tests, `.env` files, Grafana JSONs, and `.git` metadata are excluded from the published container image `krlsedu/huawei-metrics`.
