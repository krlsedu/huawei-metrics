Release Notes - v26.53.006

Abaixo estão as notas de atualização para a versão v26.53.006. Esta versão introduz a padronização e o cálculo de tráfego WAN uniforme por cliente, aprimorando a precisão da coleta e consolidação volumétrica no serviço de métricas. Além disso, foram adicionados novos dashboards analíticos no Grafana com suporte a ClickHouse e Prometheus (em inglês e português), acompanhados de cobertura de testes unitários e atualizações na documentação.

## 🚀 Features
* **Métricas / Tráfego WAN:** Implementação do cálculo e distribuição uniforme de tráfego de rede WAN por cliente, permitindo a segregação e mensuração precisa da volumetria trafegada nos dispositivos Huawei. A mudança entrega novos painéis no Grafana com suporte nativo a backends ClickHouse e Prometheus (em versões pt-BR e en), garantindo maior observabilidade operacional, rastreabilidade de consumo de banda por assinante e base analítica confiável para relatórios (`services/Metrics.py`).
  * *Commit: `cd5acdc` | Autor: @krlsedu*

## 🐛 Fixes
*(Nenhuma alteração desta categoria nesta versão)*

## 🔧 Chore
*(Nenhuma alteração desta categoria nesta versão)*