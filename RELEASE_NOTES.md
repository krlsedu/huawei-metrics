Release Notes - v26.53.001

Abaixo estão as notas de atualização para a versão v26.53.001. Esta versão foca na padronização e modernização da infraestrutura do repositório para o ecossistema open-source, substituindo pipelines legadas de CI/CD por automações nativas do GitHub Actions. Além disso, introduz e aprimora dashboards analíticos detalhados no Grafana com suporte multilíngue para métricas Huawei integradas ao Prometheus e ClickHouse, garantindo maior observabilidade e facilidade de contribuição.

## 🚀 Features
* **Observabilidade / Grafana:** Implementação e estruturação inicial de dashboards analíticos dedicados ao monitoramento de métricas Huawei, fornecendo suporte multilíngue (Inglês e Português do Brasil) e compatibilidade com ClickHouse e Prometheus como backends de dados (`grafana/`).
  * *Commit: `e877a2b` | Autor: @krlsedu*
* **Observabilidade / Dashboards Huawei:** Expansão e enriquecimento dos dashboards do Grafana para métricas Huawei em ClickHouse e Prometheus, adicionando novos painéis analíticos detalhados e ajustando visualizações para aprimorar a capacidade de diagnóstico operacional e observabilidade de infraestrutura (`grafana/dashboard_huawei_prometheus_pt-BR.json`).
  * *Commit: `9a14e1a` | Autor: @krlsedu*

## 🐛 Fixes
*(Nenhuma alteração desta categoria nesta versão)*

## 🔧 Chore
* **Governança & Open-Source:** Preparação completa da estrutura do repositório para padrões de código aberto, migrando do Jenkinsfile legado para fluxos do GitHub Actions (`ci.yml`), configurando templates estruturados de PRs e Issues, adicionando diretrizes de contribuição (`CONTRIBUTING.md`), conduta, segurança (`SECURITY.md`), variáveis de exemplo (`.env.example`) e documentações bilíngues (`README.pt-BR.md`) (`.github/`).
  * *Commit: `e877a2b` | Autor: @krlsedu*
* **CI/CD / Automação de Release:** Implementação do workflow automatizado de geração de arquivos de release (`release-file.yml`) e ajuste nas rotinas de notificações do pipeline (`notify-cicd.yml`), assegurando entregas consistentes, rastreabilidade dos artefatos publicados e integridade na execução contínua (`.github/workflows/release-file.yml`).
  * *Commit: `69d3823` | Autor: @krlsedu*