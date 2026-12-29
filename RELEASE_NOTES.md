Release Notes - v26.53.004

Abaixo estão as notas de atualização para a versão v26.53.004. Esta versão introduz o suporte à coleta e monitoramento de tráfego de satélites em redes Mesh para roteadores Huawei, expandindo a capacidade de telemetria do sistema. Com a integração de novas métricas no Prometheus e a disponibilização de painéis dedicados no Grafana, a operação passa a ter visibilidade granular do consumo e fluxo de dados em nós secundários da topologia.

## 🚀 Features
* **Métricas Mesh / Monitoramento Huawei:** Implementada a funcionalidade de coleta e exportação de métricas de tráfego de dados (bytes trafegados e pacotes) provenientes de satélites Mesh em equipamentos Huawei. A motivação técnica foi suprir a falta de observabilidade do volume de dados roteado por nós secundários, permitindo que a camada de monitoramento consolide informações completas da topologia distribuída. Como impacto prático, foram atualizados os dashboards no Grafana (versões PT-BR e EN) com painéis dedicados ao tráfego Mesh, ampliados os testes unitários cobrindo cenários de parsing dessas métricas e atualizadas as documentações de referência para facilitar a homologação e operação (`services/Metrics.py`).
  * *Commit: `4620e76` | Autor: @krlsedu*

## 🐛 Fixes
*(Nenhuma alteração desta categoria nesta versão)*

## 🔧 Chore
*(Nenhuma alteração desta categoria nesta versão)*