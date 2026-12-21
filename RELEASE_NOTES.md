Release Notes - v26.52.002

Abaixo estão as notas de atualização para a versão v26.52.002. Esta versão tem como foco principal o aumento da resiliência na comunicação com a API da Huawei, implementando mecanismos automáticos de renovação de sessão e mitigação de estados obsoletos (*stale*). Com essas melhorias estruturais e a adição de cobertura de testes unitários, garante-se maior estabilidade na coleta contínua de métricas sem interrupções operacionais causadas por sessões expiradas.

## 🚀 Features
*(Nenhuma alteração desta categoria nesta versão)*

## 🐛 Fixes
* **Huawei Service / Sessão:** Implementada a renovação automática da sessão ao identificar respostas com status HTTP 404 e adicionado mecanismo de proteção contra dados ou conexões obsoletas (*stale session*), assegurando nova autenticação transparente antes de reexecutar as chamadas. Essa alteração foi motivada por falhas intermitentes em requisições de métricas onde a API externa invalidava o identificador de sessão sem aviso explícito, resultando em erros 404 contínuos e retenção de conexões inoperantes. Como impacto direto, a coleta de dados de métricas passa a ser autorrecuperável, evitando degradação nos serviços dependentes e eliminando a necessidade de reinicializações manuais da aplicação (`services/Huawei.py`).
  * *Commit: `2ec7472` | Autor: @krlsedu*

## 🔧 Chore
*(Nenhuma alteração desta categoria nesta versão)*