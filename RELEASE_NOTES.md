Release Notes - v26.53.005

Abaixo estão as notas de atualização para a versão v26.53.005. Esta versão introduz melhorias significativas na arquitetura de coleta de métricas dos dispositivos Huawei, implementando uma rotina de sub-polling com intervalo de 3 segundos e contadores contínuos. As mudanças aprimoram a granularidade temporal do monitoramento, garantem maior precisão no rastreamento de dados históricos no Prometheus/Grafana e atualizam a cobertura de testes e documentações operacionais.

## 🚀 Features
* **Métricas / Coleta Huawei:** Implementação do mecanismo de sub-polling de alta frequência com ciclo de 3 segundos e cálculo de métricas em contadores contínuos (`services/Metrics.py`). A alteração foi desenvolvida para atender à demanda de telemetria em tempo real (CSCTRACKER-232), permitindo capturar picos curtos e oscilações rápidas que anteriormente eram perdidos por janelas de coleta espaçadas. O impacto inclui dashboards no Grafana consideravelmente mais precisos, menor taxa de distorção em cálculos de taxas (`rate`/`irate`) e maior confiabilidade na observabilidade das interfaces e tráfego dos equipamentos Huawei.
  * *Commit: `e2cfecd` | Autor: @krlsedu*

## 🐛 Fixes
*(Nenhuma alteração desta categoria nesta versão)*

## 🔧 Chore
*(Nenhuma alteração desta categoria nesta versão)*