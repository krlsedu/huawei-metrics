Release Notes - v26.52.003

Abaixo estão as notas de atualização para a versão v26.52.003. Esta versão introduz a instrumentação e exportação de métricas de taxa de enlace (link rate) Wi-Fi para o Prometheus, ampliando a observabilidade sobre o desempenho de rede dos dispositivos monitorados. Com isso, torna-se possível identificar degradações de conectividade sem fio com maior precisão e enriquecer dashboards operacionais e alertas técnicos.

## 🚀 Features
* **Métricas / Monitoramento:** Implementação da coleta e exposição da métrica de taxa de enlace Wi-Fi (link rate) para raspagem pelo Prometheus, permitindo o acompanhamento em tempo real da velocidade de negociação da interface sem fio dos dispositivos. Essa adição visa sanar a falta de visibilidade sobre a camada física de conexão dos equipamentos suportados (como modems/roteadores Huawei), possibilitando que equipes de operação e engenharia identifiquem gargalos de throughput e instabilidades de sinal antes que afetem criticamente o usuário final (`services/Metrics.py`).
  * *Commit: `345a8ec` | Autor: @krlsedu*

## 🐛 Fixes
*(Nenhuma alteração desta categoria nesta versão)*

## 🔧 Chore
*(Nenhuma alteração desta categoria nesta versão)*