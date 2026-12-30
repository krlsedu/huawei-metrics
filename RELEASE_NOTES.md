Release Notes - v26.53.007

Abaixo estão as notas de atualização para a versão v26.53.007. Esta versão traz aprimoramentos significativos de observabilidade ao introduzir faixas de velocidade de Internet nos dashboards analíticos do Grafana tanto para ClickHouse quanto para Prometheus. Além disso, foi implementado um mecanismo de proteção contra estouro de inteiros de 32 bits (uint32 overflow) no cálculo de métricas de tráfego de rede WAN, garantindo precisão e confiabilidade nas telemetrias coletadas.

## 🚀 Features
* **Dashboards / Observabilidade:** Implementação de faixas de classificação e monitoramento de velocidade de Internet nos dashboards do Grafana para fontes de dados ClickHouse e Prometheus, cobrindo internacionalização completa em português e inglês. A alteração visa enriquecer a visualização de telemetria de rede de equipamentos Huawei, permitindo que operadores identifiquem instantaneamente perfis e padrões de consumo de banda por faixas operacionais configuradas (`grafana/dashboard_huawei_clickhouse_pt-BR.json`).
  * *Commit: `02c0979` | Autor: @krlsedu*

## 🐛 Fixes
* **Métricas / WAN:** Implementação de tratamento e blindagem contra overflow de contadores inteiros não assinados de 32 bits (`uint32`) no processamento de tráfego de interface WAN, acompanhada da introdução de variáveis de ambiente de suporte, documentação e suíte abrangente de testes unitários. A alteração soluciona distorções numéricas ou picos incorretos (spikes) no cálculo de taxas quando os contadores de bytes do hardware sofrem reset cíclico ao atingirem o limite máximo de 4 GB, garantindo a integridade dos dados históricos de consumo (`services/Metrics.py`).
  * *Commit: `b750a71` | Autor: @krlsedu*

## 🔧 Chore
*(Nenhuma alteração desta categoria nesta versão)*