Release Notes - v26.53.003

Abaixo estão as notas de atualização para a versão v26.53.003. Esta versão introduz a expansão da capacidade de telemetria e monitoramento de dispositivos Huawei, implementando a coleta detalhada do estado de portas Ethernet, parâmetros de rádios e tempo de atividade (uptime). Além dos coletores e métricas atualizados, foram disponibilizados dashboards analíticos completos para Grafana com suporte a Prometheus e ClickHouse em múltiplos idiomas, acompanhados da atualização de testes e documentação do ambiente.

## 🚀 Features
* **Monitoramento Huawei / Coleta de Métricas:** Implementação da extração e processamento de novas métricas operacionais para equipamentos Huawei, englobando o status e tráfego de portas Ethernet, métricas de interfaces de rádio e telemetria de uptime do sistema. A motivação técnica foi suprir a demanda de observabilidade detalhada (CSCTRACKER-231) para garantir visibilidade da integridade física e de enlace dos dispositivos em tempo real. Como impacto prático, o sistema passa a fornecer séries temporais enriquecidas expostas via Prometheus e armazenadas no ClickHouse, acompanhadas de suítes de dashboards dedicados no Grafana (em inglês e português) e cobertura de testes automatizados para validação da integridade dos dados coletados (`services/Huawei.py`).
  * *Commit: `0d9d6e3` | Autor: @krlsedu*

## 🐛 Fixes
*(Nenhuma alteração desta categoria nesta versão)*

## 🔧 Chore
*(Nenhuma alteração desta categoria nesta versão)*