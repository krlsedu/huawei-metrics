Release Notes - v26.52.001

Abaixo estão as notas de atualização para a versão v26.52.001. Esta versão consolida a evolução completa do exportador de métricas Huawei AX3 Pro, implementando autenticação robusta via SCRAM-SHA256, suporte avançado a topologia Mesh e métricas detalhadas de tráfego LAN/WAN. Além disso, foram integrados fluxos de ingestão em segundo plano para persistência analítica no ClickHouse, suporte a Prometheus e melhorias abrangentes de observabilidade, resiliência e esteira de CI/CD.

## 🚀 Features
* **Autenticação e Topologia Mesh:** Implementada a migração para autenticação SCRAM-SHA256 e adicionado suporte completo à coleta de métricas de nós em rede Mesh (`services/Huawei.py`).
  * *Commit: `c2b3664` | Autor: @krlsedu*
* **Integração ClickHouse:** Adicionado pipeline de ingestão de dados em segundo plano e persistência de métricas em formato JSON no banco analítico ClickHouse para retenção histórica (`service/ClickHouseDb.py`).
  * *Commit: `65dcb7f` | Autor: @krlsedu*
* **Métricas WAN:** Implementada a extração de métricas de tráfego WAN no scraper, permitindo o acompanhamento de throughput e status das interfaces externas (`services/Huawei.py`).
  * *Commit: `9510e42` | Autor: @krlsedu*
* **Health Check:** Adicionado endpoint dedicado de health check e método de validação de conectividade (`is_valid`) com o roteador (`app.py`).
  * *Commit: `ba15179` | Autor: @krlsedu*
* **Exposição Prometheus:** Implementada a exportação de métricas nativas para Prometheus e inclusão de dashboard padrão no repositório (`app.py`).
  * *Commit: `4433d60` | Autor: @krlsedu*
* **Infraestrutura Docker e Dashboard:** Adicionada a stack em Docker Compose junto à criação inicial do dashboard para Grafana (`docker-compose.yml`).
  * *Commit: `6ab181a` | Autor: @krlsedu*
* **CORS:** Habilitado o suporte a Cross-Origin Resource Sharing (CORS) e parametrizações de execução no servidor Flask (`app.py`).
  * *Commit: `eedcb01` | Autor: @krlsedu*
* **Core Inicial:** Desenvolvida a estrutura base de scraping dos roteadores Huawei e conversão inicial para métricas de monitoramento (`services/Huawei.py`).
  * *Commit: `eb9945f` | Autor: @krlsedu*

## 🐛 Fixes
* **Formatação de Timestamp:** Corrigida a formatação de data/hora no JSON de métricas para garantir a inclusão de timezone-aware datetime e consistência temporal (`services/Metrics.py`).
  * *Commit: `a8a6c23` | Autor: @krlsedu*
* **Tratamento de Exceções em Métricas:** Aprimorado o tratamento de exceções durante o parsing e conversão de métricas e respostas do health check, evitando quebras inesperadas no serviço (`app.py`).
  * *Commit: `834d50b` | Autor: @krlsedu*

## 🔧 Chore
* **Atualização de Documentação e Nomenclaturas:** Refatorados nomes de funções e variáveis para maior legibilidade, aprimorados logs de execução e revisada a documentação do README (`README.md`).
  * *Commit: `d79ba07` | Autor: @krlsedu*
* **Tipagem de Configuração:** Implementada a conversão explícita da variável de ambiente `TIME_SLEEP` para número inteiro antes da instanciação de threads (`app.py`).
  * *Commit: `47c5ec2` | Autor: @krlsedu*
* **Parametrização de Intervalos:** Substituídos valores estáticos de tempo de espera pela variável dinâmica `time_sleep` nos loops de monitoramento (`app.py`).
  * *Commit: `abd58f1` | Autor: @krlsedu*
* **Validação de Inicialização:** Adicionada verificação condicional da variável `TIME_SLEEP` antes do despacho da thread de background (`app.py`).
  * *Commit: `855c428` | Autor: @krlsedu*
* **Configuração de Background Thread:** Injetada a variável de ambiente `TIME_SLEEP` diretamente no método `monitorar_huawei_background` para controle granular de ciclo (`app.py`).
  * *Commit: `e0a78d3` | Autor: @krlsedu*
* **Segregação de Scraping:** Separada a rotina de scraping de WAN em uma thread dedicada em segundo plano com intervalo de 5s e tratamento aprimorado de erros (`app.py`).
  * *Commit: `b82041f` | Autor: @krlsedu*
* **Padronização de Schema no ClickHouse:** Renomeada a coluna `dados` para `data` na tabela de métricas do ClickHouse para alinhamento com os padrões do banco (`service/ClickHouseDb.py`).
  * *Commit: `8a8a47e` | Autor: @krlsedu*
* **Refatoração no Cálculo de Métricas:** Padronizadas as regras de cálculo de tráfego LAN/WAN e alinhada a estrutura de JSON aos padrões Prometheus (`services/Metrics.py`).
  * *Commit: `b54a276` | Autor: @krlsedu*
* **Refatoração de Tratamento de Erros:** Atualizada a lógica de tratamento de exceções e a variável de controle da checagem de integridade (`app.py`).
  * *Commit: `b3c7e6a` | Autor: @krlsedu*
* **Ajuste de Validação de Health:** Refatorado o método `is_valid` transferindo a responsabilidade da camada de métricas para a integração do roteador (`services/Huawei.py`).
  * *Commit: `72ad3e1` | Autor: @krlsedu*
* **Governança:** Adicionado o Código de Conduta do projeto (`CODE_OF_CONDUCT.md`).
  * *Commit: `d983d07` | Autor: @krlsedu*
* **Licenciamento:** Adicionado o arquivo de licença de software ao projeto (`LICENSE`).
  * *Commit: `b7c4ae9` | Autor: @krlsedu*
* **Ajuste de Documentação:** Removidas seções depreciadas de histórico de versões e autores do README (`README.md`).
  * *Commit: `f6466e3` | Autor: @krlsedu*
* **Documentação de Execução:** Documentadas as instruções de execução local e comandos recomendados para deploy no README (`README.md`).
  * *Commit: `2e182f6` | Autor: @krlsedu*
* **Refatoração de Métricas:** Ajustes internos nas regras de extração e conversão de valores nas métricas coletadas (`services/Metrics.py`).
  * *Commit: `8107d57` | Autor: @krlsedu*
* **Configuração de CI/CD:** Adicionadas credenciais SSH ao Jenkinsfile e atualizada a definição do serviço no Docker (`Jenkinsfile`).
  * *Commit: `e99329c` | Autor: @krlsedu*
* **Otimização de Build:** Simplificado o Dockerfile reduzindo etapas e ajustado o caminho alvo do scraper no módulo Huawei (`Dockerfile`).
  * *Commit: `41784b6` | Autor: @krlsedu*
* **Roteamento de Endpoint:** Alterado o caminho de entrega das métricas de monitoramento para a rota `/prometheus-metrics` (`app.py`).
  * *Commit: `5ad43e7` | Autor: @krlsedu*
* **Limpeza de Binários:** Removidos binários herdados do PhantomJS e refatoradas chamadas no pipeline Jenkins e dependências Docker (`Dockerfile`).
  * *Commit: `00b57bd` | Autor: @krlsedu*
* **Configuração do Git:** Ignorados arquivos e saídas de log no repositório (`.gitignore`).
  * *Commit: `496b240` | Autor: @krlsedu*
* **Limpeza de Artefatos:** Removidos arquivos de log de ghostdriver rastreados indevidamente no repositório (`ghostdriver.log`).
  * *Commit: `4d6acc6` | Autor: @krlsedu*
* **Geração de Build 26.14.008:** Atualizada a versão base e os registros de release notes (`version.txt`).
  * *Commit: `f9a6ab6` | Autor: @krlsedu*
* **Geração de Build 26.14.007:** Atualizada a versão base e os registros de release notes (`version.txt`).
  * *Commit: `28ac8c2` | Autor: @krlsedu*
* **Geração de Build 26.14.006:** Atualizada a versão base e os registros de release notes (`version.txt`).
  * *Commit: `67c37c6` | Autor: @krlsedu*
* **Geração de Build 26.14.005:** Atualizada a versão base e os registros de release notes (`version.txt`).
  * *Commit: `5641a04` | Autor: @krlsedu*
* **Geração de Build 26.14.004:** Atualizada a versão base e os registros de release notes (`version.txt`).
  * *Commit: `a2a41de` | Autor: @krlsedu*
* **Geração de Build 26.14.003:** Atualizada a versão base e os registros de release notes (`version.txt`).
  * *Commit: `ede53fa` | Autor: @krlsedu*
* **Geração de Build 26.14.002:** Atualizada a versão base e os registros de release notes (`version.txt`).
  * *Commit: `633e213` | Autor: @krlsedu*
* **Sincronização de Build 26.14.003:** Sincronizadas atualizações nas rotinas de métricas e compose na esteira (`app.py`).
  * *Commit: `b92bd51` | Autor: @krlsedu*
* **Geração de Build 26.14.001:** Atualizada a versão base e os registros de release notes (`version.txt`).
  * *Commit: `5b12e86` | Autor: @krlsedu*
* **Geração de Build 26.13.004:** Atualizada a versão base e referências da imagem no compose (`docker-compose.yml`).
  * *Commit: `bea5a33` | Autor: @krlsedu*
* **Geração de Build 26.13.003:** Atualizada a versão base e os registros de release notes (`version.txt`).
  * *Commit: `37c0422` | Autor: @krlsedu*
* **Geração de Build 26.13.002:** Atualizada a versão base e os registros de release notes (`version.txt`).
  * *Commit: `1a41180` | Autor: @krlsedu*
* **Geração de Build 26.13.001:** Atualizada a versão base e os registros de release notes (`version.txt`).
  * *Commit: `1be0d9a` | Autor: @krlsedu*
* **Geração de Build 23.43.002:** Incremento do arquivo de versão para build de produção (`version.txt`).
  * *Commit: `f687c6e` | Autor: @krlsedu*
* **Geração de Build 23.43.001:** Incremento do arquivo de versão para build de produção (`version.txt`).
  * *Commit: `035a1b1` | Autor: @krlsedu*
* **Geração de Build 23.42.002:** Incremento do arquivo de versão para build de produção (`version.txt`).
  * *Commit: `c294dd2` | Autor: @krlsedu*
* **Geração de Build 23.42.001:** Incremento do arquivo de versão para build de produção (`version.txt`).
  * *Commit: `428e2e6` | Autor: @krlsedu*
* **Geração de Build 23.38.001:** Incremento do arquivo de versão para build de produção (`version.txt`).
  * *Commit: `483743a` | Autor: @krlsedu*
* **Geração de Build 23.36.002:** Incremento do arquivo de versão para build de produção (`version.txt`).
  * *Commit: `a74a093` | Autor: @krlsedu*
* **Geração de Build 23.36.001:** Incremento do arquivo de versão para build de produção (`version.txt`).
  * *Commit: `0d0efdb` | Autor: @krlsedu*
* **Geração de Build 23.35.007:** Incremento do arquivo de versão para build de produção (`version.txt`).
  * *Commit: `da98344` | Autor: @krlsedu*
* **Geração de Build 23.35.006:** Incremento do arquivo de versão para build de produção (`version.txt`).
  * *Commit: `541efca` | Autor: @krlsedu*
* **Geração de Build 23.35.005:** Incremento do arquivo de versão para build de produção (`version.txt`).
  * *Commit: `56d4c22` | Autor: @krlsedu*
* **Geração de Build 23.35.004:** Incremento do arquivo de versão para build de produção (`version.txt`).
  * *Commit: `53ad59a` | Autor: @krlsedu*
* **Geração de Build 23.35.003:** Incremento do arquivo de versão para build de produção (`version.txt`).
  * *Commit: `21b2146` | Autor: @krlsedu*
* **Geração de Build 23.35.002:** Incremento do arquivo de versão para build de produção (`version.txt`).
  * *Commit: `fcb24dd` | Autor: @krlsedu*
* **Geração de Build 23.35.001:** Criação inicial do arquivo de versionamento para automação de CI (`version.txt`).
  * *Commit: `b6d2ce9` | Autor: @krlsedu*