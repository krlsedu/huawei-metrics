Release Notes - v26.53.002

Abaixo estão as notas de atualização para a versão v26.53.002. Esta versão introduz a capacidade de telemetria e monitoramento de hardware para nós de topologia Mesh em equipamentos Huawei, viabilizando a extração de métricas de consumo de CPU e memória RAM. Com essa adição, os dashboards do Grafana passam a exibir dados granulares de desempenho por nó, acompanhados por atualizações abrangentes na documentação do projeto e cobertura por testes automatizados.

## 🚀 Features
* **Monitoramento / Huawei:** Implementada a rotina de extração, tratamento e consolidação das métricas de consumo de CPU e memória RAM para nós de rede Mesh em dispositivos Huawei, expandindo os serviços de coleta e as camadas de persistência para Prometheus e ClickHouse. A motivação foi preencher uma lacuna de visibilidade operacional sobre o estresse computacional de cada nó satélite na malha Wi-Fi, permitindo identificar gargalos de processamento ou vazamentos de memória antes que degradem a experiência de conexão. Como resultado, os operadores ganham novos painéis completos nos dashboards em inglês e português, possibilitando diagnósticos proativos e acompanhamento contínuo da saúde dos nós da topologia Mesh (`services/Huawei.py`).
  * *Commit: `e45a216` | Autor: @krlsedu*

## 🐛 Fixes
*(Nenhuma alteração desta categoria nesta versão)*

## 🔧 Chore
*(Nenhuma alteração desta categoria nesta versão)*