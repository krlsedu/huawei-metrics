Release Notes - v26.52.004

Abaixo estão as notas de atualização para a versão v26.52.004. Esta versão foca na estabilização e precisão do cálculo de métricas de rede para equipamentos Huawei, eliminando flutuações anômalas nas séries temporais de tráfego. Com a correção do comportamento de dente de serra no throughput LAN e a adição de testes automatizados dedicados, garante-se maior confiabilidade na observabilidade e no monitoramento de performance da infraestrutura.

## 🚀 Features
*(Nenhuma alteração desta categoria nesta versão)*

## 🐛 Fixes
* **Métricas / Huawei:** Correção do comportamento de dente de serra (oscilações espúrias e alternâncias bruscas de picos e vales) observado na consolidação da taxa de transmissão da interface LAN. A lógica de coleta e cálculo diferencial de tráfego foi reestruturada para tratar adequadamente variações de contadores e intervalos de amostragem, assegurando curvas de consumo suaves e fidedignas aos dashboards de monitoramento (`services/Metrics.py`).
  * *Commit: `e9d53a6` | Autor: @krlsedu*

## 🔧 Chore
*(Nenhuma alteração desta categoria nesta versão)*