[English](README.md) | **Português (Brasil)**

# Huawei Metrics — Prometheus Exporter (AX3 Pro & HarmonyOS Mesh+)

[![CI](https://github.com/krlsedu/huawei-metrics/actions/workflows/ci.yml/badge.svg)](https://github.com/krlsedu/huawei-metrics/actions/workflows/ci.yml)
[![Licença: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11%2B%20%7C%203.15-blue.svg)](https://www.python.org/)
[![Docker Hub](https://img.shields.io/badge/Docker%20Hub-krlsedu%2Fhuawei--metrics-2496ED?logo=docker&logoColor=white)](https://hub.docker.com/r/krlsedu/huawei-metrics)

Exportador Prometheus leve e 100% HTTP puro para roteadores Huawei (**AX3 Pro** e redes **HarmonyOS Mesh+** com nós satélites como **AX3S**). Autentica diretamente via API HTTP **SCRAM-SHA256** nativa da Huawei (zero Selenium/PhantomJS/navegador), coleta tráfego LAN/WAN, sinal Wi-Fi (RSSI), qualidade de sinal, taxa de link PHY e topologia Mesh em uma única thread produtora *thread-safe*, expõe `/prometheus-metrics` (e `/metrics`) via Waitress WSGI e opcionalmente persiste séries históricas no **ClickHouse**.

---

## Arquitetura

```mermaid
flowchart LR
    R["Roteador Huawei Principal<br/>(AX3 Pro / HarmonyOS Mesh+)<br/>+ Satélites Mesh (ex.: AX3S)"] --> HC["HuaweiClient<br/>HTTP Puro SCRAM-SHA256<br/>Renovação Automática de Sessão/CSRF"]
    HC --> SW["ScrapeWorker<br/>Thread Única em Background<br/>Backoff Exponencial"]
    SW --> MC["MetricsCollector<br/>Filtro de Ativos, Topologia Mesh<br/>Proteção Counter Reset e Ciclo 30s"]
    MC --> MS["MetricsState<br/>Snapshot Thread-Safe em Memória<br/>Guarda de Staleness (HTTP 503)"]
    MC -.->|"Opcional (se CH_HOST definido)"| CH["ClickHouseDb<br/>network_metrics + TTL"]
    MS --> API["API HTTP Waitress WSGI<br/>/prometheus-metrics, /metrics<br/>/json-metrics, /mesh-topology<br/>/deviceinfo, /health"]
    API --> PROM["Prometheus"]
    PROM --> GRAF["Dashboards Grafana<br/>(PT-BR & EN)"]
    CH -.-> GRAF
```

---

## Principais Recursos

- **Autenticação HTTP Pura SCRAM-SHA256 (Zero Browser):** Autentica diretamente em `/api/system/user_login_nonce` e `/api/system/user_login_proof` usando `requests.Session` (ordem HMAC invertida da Huawei com fallback RFC 5802), renova sessão/CSRF automaticamente em respostas `401`/`403`/`404` ou redirecionamentos HTML e interrompe tentativas imediatamente quando o roteador retorna `wait_time` (proteção contra lockout).
- **Suporte Nativo a HarmonyOS Mesh+ e Roaming:** Correlaciona `/api/device/topology` com `/api/system/HostInfo` para associar cada cliente ativo ao seu nó Mesh atual (`mesh_node`), monitora o status online e a quantidade de clientes por satélite e expõe a hierarquia completa em `GET /mesh-topology`.
- **Métricas de Sinal Wi-Fi e Link Rate PHY:** Exporta `huawei_device_rssi_dbm` (com fallback automático `rssi - 100` para clientes em satélites Mesh que retornam `staRssi: 0`), `huawei_device_signal_quality` (`0–100`) e `huawei_device_link_rate_mbps`.
- **Suavização do Ciclo de 30s e Proteção contra Counter Reset:** Elimina efeito dente de serra e picos artificiais 2x/3x causados pelo flush em lote de ~30s do AX3 Pro ancorando o timestamp na última mudança real e mantendo a última taxa válida até `RATE_IDLE_TIMEOUT_SECONDS` (padrão `65s`) sem duplicar bytes acumulados, além de `max(0, delta)` contra reinícios ou reconexões.
- **Produtor-Consumidor Thread-Safe e Guarda de Staleness:** Apenas o `ScrapeWorker` consulta o roteador. As rotas HTTP leem o último snapshot em memória instantaneamente e retornam `503` (com `huawei_exporter_scrape_success 0`) caso a coleta expire (`> HEALTH_MAX_AGE_SECONDS`).
- **Foco em Clientes Ativos:** Tráfego e RSSI são exportados apenas para dispositivos ativos (`Active: true`) + `Wan`, mantendo a cardinalidade enxuta no Prometheus enquanto `huawei_devices_online_total` e `huawei_devices_offline_total` registram os totais globais.
- **Persistência Opcional no ClickHouse:** 100% opcional e ativada somente quando `CH_HOST` estiver definido, preservando o schema `(timestamp, host, data)` com TTL configurável (`CH_TTL_DAYS=90`).
- **Imagem Docker Slim de Produção:** Waitress WSGI sobre `python:3.15-slim` com `.dockerignore` em whitelist estrita.

---

## Modelos Testados e Compatibilidade

| Papel | Modelo / Firmware Testado | Observações |
| :--- | :--- | :--- |
| **Roteador Principal** | Huawei WiFi AX3 Pro (HarmonyOS 3.0.3 / HiLink) | Suporte completo: tráfego LAN/WAN, RSSI Wi-Fi, link rate, deviceinfo, status WAN e topologia Mesh. |
| **Satélite Mesh** | Huawei WiFi AX3S / satélites HarmonyOS Mesh+ | Clientes conectados aparecem na topologia com `mesh_node`, `interface`, `rssi_dbm`, `signal_quality`, `link_rate_mbps` e tráfego WAN ao vivo integrado via `UpRate`/`DownRate`. *(Ver nota abaixo.)* |

> **Limitação do Firmware Huawei HarmonyOS Mesh+ (Tráfego Local LAN↔LAN vs. Internet/WAN):**
> No HarmonyOS 3.0.3 (AX3 Pro + satélites Mesh), os contadores acumulados `TxKBytes`/`RxKBytes` congelam para clientes conectados a um nó satélite, enquanto `UpRate`/`DownRate` (KB/s) em `/api/system/HostInfo` contabilizam **apenas tráfego de Internet (WAN) que passa pelo NAT**. Consequentemente, qualquer tráfego estritamente local **LAN↔LAN (Camada 2)** em clientes de satélites — como transferências de arquivos SMB/NAS, backups locais ou streams de mídia/vídeo na rede interna, **independentemente do protocolo** — não é reportado pelo firmware do roteador.
>
> | Família de Métricas | Clientes no Roteador Principal | Clientes em Satélites Mesh | O que Mede |
> | :--- | :--- | :--- | :--- |
> | `huawei_network_traffic_*` | Exato via `TxKBytes`/`RxKBytes` (**LAN↔LAN + WAN**, IPv4 e IPv6) | Integrado via `UpRate`/`DownRate` (**somente WAN**) | Máxima visibilidade total por nó; tráfego local LAN↔LAN aparece apenas para clientes conectados ao roteador principal. |
> | `huawei_client_wan_traffic_*` | Integrado via `UpRate`/`DownRate` (**somente WAN**) | Integrado via `UpRate`/`DownRate` (**somente WAN**) | Comparação uniforme de consumo de Internet entre todos os nós Mesh (exclui LAN↔LAN em todos os nós; sujeito ao piso inteiro de `1 KB/s` e limitações de IPv6 do firmware). |
>
> Consulte a Wiki ([Mesh Support & Router Quirks](https://github.com/krlsedu/huawei-metrics/wiki/Mesh-Support-and-Router-Quirks#4-mesh-satellite-traffic-accounting-lan-to-lan-vs-wan)) para detalhes técnicos completos.

Outros roteadores Huawei HarmonyOS / HiLink que exponham `/api/system/user_login_nonce`, `/api/system/user_login_proof`, `/api/system/HostInfo` e `/api/ntwk/wan?type=active` também são compatíveis. Endpoints opcionais (`/api/device/topology`, `/api/ntwk/wandetect`, `/api/system/deviceinfo`) degradam de forma segura caso não sejam suportados.

---

## Quick Start (Docker Compose)

Configuração standalone pronta para uso com a imagem pública no Docker Hub (modo apenas Prometheus, sem necessidade de ClickHouse):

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
      # Opcional: descomente CH_HOST para ativar persistência no ClickHouse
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

Suba o serviço:

```bash
docker compose up -d
```

Para desenvolvimento local, o [`docker-compose.yml`](docker-compose.yml) na raiz do repositório mantém `build: .` em conjunto com a tag da imagem pública (`docker compose up --build`).

> Consulte [`.env.example`](.env.example) para ver todas as variáveis de ambiente disponíveis e [`SECURITY.md`](SECURITY.md) para recomendações de hardening.

---

## Configuração

| Variável | Obrigatória | Padrão | Descrição |
| :--- | :---: | :--- | :--- |
| `HUAWEI_HOST` | Sim | — | IP ou URL base do roteador (ex.: `192.168.3.1` ou `http://192.168.3.1`). |
| `HUAWEI_USER` | Não | `admin` | Usuário administrador do roteador. |
| `HUAWEI_PASSWORD` | Sim | — | Senha administradora do roteador. |
| `HUAWEI_TIMEOUT` | Não | `10` | Timeout HTTP em segundos por requisição ao roteador. |
| `TIME_SLEEP` | Não | `15` | Intervalo de coleta completa e persistência (*scrape*) em segundos. |
| `RATE_POLL_INTERVAL_SECONDS` | Não | `3` | Sub-coleta leve (em segundos) entre scrapes completos para integrar `UpRate`/`DownRate` de satélites Mesh e WAN em alta resolução (`0` desativa). |
| `MAX_VALID_RATE_MBPS` | Não | `1000` | Teto físico do link em Mbps para descartar picos impossíveis de overflow `uint32` do firmware Huawei (`16,77 Gbps` a cada 4 GiB na WAN); use `0` para desativar. |
| `RATE_IDLE_TIMEOUT_SECONDS` | Não | `65` | Tempo em segundos para segurar a última taxa LAN válida entre os ciclos de ~30s do roteador antes de zerar. |
| `HEALTH_MAX_AGE_SECONDS` | Não | `max(TIME_SLEEP*3, 60)` | Idade máxima do snapshot em segundos antes de `/health` e `/prometheus-metrics` retornarem `503`. |
| `PORT` | Não | `5000` | Porta HTTP de escuta. |
| `WSGI_THREADS` | Não | `8` | Número de threads worker do Waitress WSGI. |
| `LOG_LEVEL` | Não | `INFO` | Nível de log Python (`DEBUG`, `INFO`, `WARNING`, `ERROR`). |
| `DEBUG` | Não | `0` | Use `1` apenas para servidor dev Flask local; mantenha `0` para Waitress em produção. |
| `CH_HOST` | Não | *(vazio)* | Host do ClickHouse. Deixe vazio para rodar apenas em modo Prometheus. |
| `CH_PORT` | Não | `8123` | Porta HTTP do ClickHouse. |
| `CH_USER` | Não | `admin` | Usuário do ClickHouse. |
| `CH_PASS` | Não | *(vazio)* | Senha do ClickHouse. |
| `CH_DB` | Não | `default` | Banco de dados do ClickHouse. |
| `CH_TTL_DAYS` | Não | `90` | Retenção TTL em dias para a tabela `network_metrics` (mínimo `1`). |

---

## Endpoints HTTP

| Endpoint | Método | Descrição |
| :--- | :---: | :--- |
| `/prometheus-metrics` | `GET` | Exposição Prometheus (`0.0.4`) servida a partir do último snapshot válido (`503` com `huawei_exporter_scrape_success 0` se vencido ou não inicializado). |
| `/metrics` | `GET` | Alias padrão do Prometheus para `/prometheus-metrics`. |
| `/json-metrics` | `GET` | Últimas métricas dos dispositivos ativos e da interface `Wan` em JSON. |
| `/mesh-topology` | `GET` | Hierarquia HarmonyOS Mesh+: nó principal, satélites, status online, interface/RSSI de backhaul e clientes conectados por nó. |
| `/deviceinfo` | `GET` | Metadados sanitizados do roteador (`csrf_param` e `csrf_token` removidos). |
| `/health` | `GET` | Health check de frescor (`200` se atualizado, `503` se vencido ou com falha), incluindo idade da coleta, erros consecutivos e status do ClickHouse. |

---

## Métricas Prometheus Exportadas

| Métrica | Tipo | Labels | Descrição |
| :--- | :---: | :--- | :--- |
| `huawei_network_traffic_rate` | Gauge | `host`, `direction`, `unit="Kbps"`, `mesh_node`, `interface` | Taxa de tráfego em Kbps por dispositivo ativo e `Wan` (`tx` / `rx`). |
| `huawei_network_traffic_count` | Gauge | `host`, `direction`, `unit="KBytes"`, `mesh_node`, `interface` | Tráfego transferido no último delta de coleta em KBytes. |
| `huawei_network_traffic_sum` | Counter | `host`, `direction`, `unit="KBytes"`, `mesh_node`, `interface` | Total acumulado de tráfego em KBytes. |
| `huawei_client_wan_traffic_rate` | Gauge | `host`, `direction`, `unit="Kbps"`, `mesh_node`, `interface` | Taxa uniforme de tráfego exclusivamente Internet (WAN) por cliente em Kbps em todos os nós Mesh (exclui tráfego local LAN↔LAN). |
| `huawei_client_wan_traffic_count` | Gauge | `host`, `direction`, `unit="KBytes"`, `mesh_node`, `interface` | Volume de tráfego exclusivamente Internet (WAN) por cliente no último intervalo de coleta em KBytes. |
| `huawei_client_wan_traffic_sum` | Counter | `host`, `direction`, `unit="KBytes"`, `mesh_node`, `interface` | Total acumulado uniforme de tráfego Internet (WAN) por cliente em KBytes (contínuo em roaming Mesh). |
| `huawei_device_rssi_dbm` | Gauge | `host`, `mac`, `mesh_node`, `interface` | RSSI Wi-Fi em dBm dos clientes sem fio ativos. |
| `huawei_device_signal_quality` | Gauge | `host`, `mac`, `mesh_node`, `interface` | Qualidade de sinal Wi-Fi (`0–100`) dos clientes sem fio ativos. |
| `huawei_device_link_rate_mbps` | Gauge | `host`, `mac`, `mesh_node`, `interface` | Taxa PHY Wi-Fi negociada em Mbps. |
| `huawei_mesh_node_online` | Gauge | `mesh_node`, `role`, `mac` | Status online do nó Mesh (`1=online`, `0=offline`). |
| `huawei_mesh_node_clients` | Gauge | `mesh_node`, `role` | Quantidade de clientes ativos conectados a cada nó Mesh. |
| `huawei_devices_online_total` | Gauge | — | Total de dispositivos ativos (online) reportados pelo roteador. |
| `huawei_devices_offline_total` | Gauge | — | Total de dispositivos inativos (offline) conhecidos pelo roteador. |
| `huawei_devices_guest_online_total` | Gauge | — | Total de dispositivos ativos conectados à rede Wi-Fi de convidados. |
| `huawei_router_uptime_seconds` | Gauge | `model`, `firmware` | Tempo de atividade (uptime) do roteador principal em segundos. |
| `huawei_mesh_node_uptime_seconds` | Gauge | `mesh_node`, `role`, `model`, `firmware` | Uptime em segundos de cada nó Mesh descoberto (principal + satélites). |
| `huawei_router_cpu_usage_percent` | Gauge | `mesh_node`, `role`, `is_main`, `subsystem` | Uso de CPU do roteador em percentual (`0–100`) por nó Mesh descoberto e subsistema ASCII (`total`, `system`, `wifi`, `dns`, `hilink`, `smarthome`, `webservice`, `sntp`). |
| `huawei_router_memory_usage_percent` | Gauge | `mesh_node`, `role`, `is_main`, `subsystem` | Uso de memória do roteador em percentual (`0–100`) por nó Mesh descoberto e subsistema ASCII *(o firmware HarmonyOS oficial expõe apenas CPU/memória em `%` — sem sensor de temperatura)*. |
| `huawei_eth_port_status` | Gauge | `mesh_node`, `role`, `port` | Status do link físico de cada porta Ethernet por nó Mesh (`1=up`, `0=down`). |
| `huawei_eth_port_speed_mbps` | Gauge | `mesh_node`, `role`, `port` | Velocidade negociada de cada porta Ethernet em Mbps por nó Mesh (`0`, `100`, `1000`). |
| `huawei_wifi_radio_enabled` | Gauge | `mesh_node`, `role`, `band` | Estado do rádio Wi-Fi por nó Mesh e banda (`1=ativo`, `0=desativado`). |
| `huawei_wifi_radio_channel` | Gauge | `mesh_node`, `role`, `band`, `bandwidth` | Canal Wi-Fi ativo por nó Mesh e banda (`2.4GHz` / `5GHz`). |
| `huawei_wifi_radio_bandwidth_mhz` | Gauge | `mesh_node`, `role`, `band` | Largura máxima de canal Wi-Fi negociada em MHz (`20`, `40`, `80`, `160`). |
| `huawei_wifi_radio_tx_power_percent` | Gauge | `mesh_node`, `role`, `band` | Potência de transmissão do rádio Wi-Fi em percentual (`0–100`). |
| `huawei_router_firmware_update_available` | Gauge | `mesh_node`, `role`, `current_version`, `latest_version` | Indica se há atualização de firmware disponível (`1=sim`, `0=não`, em cache por `FIRMWARE_CHECK_INTERVAL_SECONDS`). |
| `huawei_wan_status` | Gauge | `access_type`, `connection_type` | Status do link WAN (`1=conectado`, `0=desconectado`). |
| `huawei_wan_ipv6_status` | Gauge | `addressing_type` | Status da conectividade IPv6 na WAN (`1=conectado`, `0=desconectado`). |
| `huawei_wan_uptime_seconds` | Gauge | — | Tempo de conexão WAN em segundos. |
| `huawei_exporter_scrape_success` | Gauge | — | Indica se a última coleta no roteador foi bem-sucedida (`1=sim`, `0=não`). |
| `huawei_exporter_last_scrape_timestamp_seconds` | Gauge | — | Timestamp Unix da última coleta bem-sucedida. |
| `huawei_exporter_scrape_duration_seconds` | Gauge | — | Duração da última coleta no roteador em segundos. |

### Configuração de Scrape no Prometheus

```yaml
scrape_configs:
  - job_name: "huawei-metrics"
    scrape_interval: 15s
    metrics_path: "/prometheus-metrics"
    static_configs:
      - targets: ["huawei_metrics:5000"]
```

---

## Dashboards Grafana (PT-BR & EN)

Dashboards prontos para importação com seletor dinâmico de datasource estão disponíveis em [`grafana/`](grafana/):

| Datasource | Português (Brasil) | English | Destaques |
| :--- | :--- | :--- | :--- |
| **Prometheus** | [`dashboard_huawei_prometheus_pt-BR.json`](grafana/dashboard_huawei_prometheus_pt-BR.json) | [`dashboard_huawei_prometheus_en.json`](grafana/dashboard_huawei_prometheus_en.json) | 49 painéis: status WAN/IPv6/roteador, visão unificada de CPU e Memória (`%`) no topo (histórico + gauges de todos os nós Mesh), saúde e uptime de todos os nós Mesh, portas Ethernet físicas (`1000/100 Mbps`), canais/largura/potência dos rádios Wi-Fi, status de firmware, clientes convidado, velocidade total da rede e da Internet (WAN), gráficos de velocidade por aparelho (por nó/banda e agregados só por aparelho), seção dedicada de tráfego exclusivo de Internet (sem LAN local) por dispositivo, RSSI e Link Rate PHY, rankings Top 10 e agregados por dispositivo, tráfego por banda e tabela de roaming Mesh. |
| **ClickHouse** *(opcional)* | [`dashboard_huawei_clickhouse_pt-BR.json`](grafana/dashboard_huawei_clickhouse_pt-BR.json) | [`dashboard_huawei_clickhouse_en.json`](grafana/dashboard_huawei_clickhouse_en.json) | 42 painéis: visão unificada de CPU e Memória (`%`) no topo (histórico + gauges de todos os nós Mesh), uptime dos nós Mesh, IPv6/convidados/firmware, portas Ethernet e rádios Wi-Fi, histórico de velocidade total da rede e da Internet (WAN), gráficos de velocidade por aparelho (por banda e agregados só por aparelho), seção dedicada de tráfego exclusivo de Internet (sem LAN local) por dispositivo, inventário Mesh ativo, histórico de RSSI, rankings Top 10 e agregados por dispositivo, tráfego por banda e contagem exata de transições de roaming Mesh. |

Importe em **Grafana -> Dashboards -> New -> Import**, envie o arquivo JSON desejado e selecione seu datasource Prometheus (ou ClickHouse) no topo.

---

## Testes Unitários Offline

```bash
python -B -m unittest discover -s tests -v
```

---

## Documentação (GitHub Wiki)

Guias detalhados estão disponíveis na **[Wiki do huawei-metrics](https://github.com/krlsedu/huawei-metrics/wiki)** *(em inglês)*:
- [Architecture](https://github.com/krlsedu/huawei-metrics/wiki/Architecture) · [Installation & Configuration](https://github.com/krlsedu/huawei-metrics/wiki/Installation-and-Configuration)
- [Prometheus Metrics & API](https://github.com/krlsedu/huawei-metrics/wiki/Prometheus-Metrics-and-API) · [Mesh Support & Router Quirks](https://github.com/krlsedu/huawei-metrics/wiki/Mesh-Support-and-Router-Quirks)
- [ClickHouse & Grafana](https://github.com/krlsedu/huawei-metrics/wiki/ClickHouse-and-Grafana) · [Troubleshooting](https://github.com/krlsedu/huawei-metrics/wiki/Troubleshooting)

---

## Comunidade e Governança

- [GitHub Wiki](https://github.com/krlsedu/huawei-metrics/wiki)
- [Guia de Contribuição](CONTRIBUTING.md)
- [Código de Conduta](CODE_OF_CONDUCT.md)
- [Política de Segurança](SECURITY.md)
- [Licença MIT](LICENSE)
