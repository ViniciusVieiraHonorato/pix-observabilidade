# PIX Observabilidade

Projeto de estudo de observabilidade com OpenTelemetry. Uma API PIX simulada gera métricas, traces e logs e envia tudo por OTLP para um OpenTelemetry Collector, que grava cada sinal no backend certo para visualização no Grafana. O objetivo final é uma arquitetura de larga escala, com gateways por sinal e collectors redundantes.

## Arquitetura alvo

```mermaid
flowchart LR
    APP["App PIX (FastAPI)<br/>SDK OpenTelemetry"]

    APP -- "OTLP" --> GM["gateway-metrics"]
    APP -- "OTLP" --> GT["gateway-traces"]
    APP -- "OTLP" --> GL["gateway-logs"]

    GM --> CM1["collector-metrics-1"] & CM2["collector-metrics-2"]
    GT -- "load balancing por trace_id" --> CT1["collector-traces-1"] & CT2["collector-traces-2"]
    GL --> CL1["collector-logs-1"] & CL2["collector-logs-2"]

    CM1 & CM2 --> PROM[("Prometheus")]
    CT1 & CT2 --> TEMPO[("Tempo")]
    CL1 & CL2 --> LOKI[("Loki")]

    PROM & TEMPO & LOKI --> GRAF["Grafana"]
```

O desenho completo, com as portas, está em [`docs/arquitetura-otel.excalidraw`](docs/arquitetura-otel.excalidraw). Para abrir, use [excalidraw.com](https://excalidraw.com) (Menu > Abrir).

## Estado atual

Hoje há um único collector, que já separa os sinais e envia cada um para o seu backend:

```mermaid
flowchart LR
    CARGA["carga.py"] -- "HTTP :8000" --> APP["App PIX + SDK"]
    APP -- "OTLP :4317" --> COL["otel-collector"]
    COL -- "métricas" --> PROM[("Prometheus")]
    COL -- "traces" --> TEMPO[("Tempo")]
    COL -- "logs" --> LOKI[("Loki")]
    PROM & TEMPO & LOKI --> GRAF["Grafana :3000"]
```

| Etapa | Situação |
|---|---|
| API PIX com falhas e latência simuladas | Pronto |
| Instrumentação com o SDK (traces, métricas e logs) | Pronto |
| Collector simples, com saída no terminal | Pronto |
| Prometheus, Tempo, Loki e Grafana via Docker Compose | Pronto |
| Correlação entre trace e log no Grafana | Pronto |
| Gateways por sinal e collectors redundantes | Próximo passo |
| Larga escala: tail sampling, filas, `memory_limiter` | Planejado |
| Dashboards RED e alertas | Planejado |

## Estrutura

| Arquivo | O que faz |
|---|---|
| `main.py` | A API PIX instrumentada. Cria spans, métricas e logs de negócio. |
| `telemetria.py` | Configura o SDK: Resource, providers, processadores em lote e exporters OTLP. |
| `carga.py` | Gera tráfego contínuo de `POST /pix`. |
| `docker-compose.yml` | Sobe o collector, o Prometheus, o Tempo, o Loki e o Grafana. |
| `otel/collector.yaml` | O collector em uso: recebe OTLP e envia cada sinal para um backend. |
| `otel/collector-simples.yaml` | A versão da Aula 2, com exporter `debug`, guardada para comparação. |
| `prometheus/prometheus.yml` | Promove `service.name`, `service.version` e `deployment.environment.name` a labels. |
| `tempo/tempo.yaml` | Recebe OTLP por gRPC e guarda os traces em disco. |
| `grafana/datasources.yaml` | Provisiona os três datasources e a correlação entre trace e log. |
| `main_v1_sem_telemetria.py` | A versão da API antes da instrumentação, guardada para comparação. |
| `requirements.txt` | Dependências Python. |

## Endpoints

| Método | Caminho | Resposta |
|---|---|---|
| `POST` | `/pix` | `201` com o pagamento criado, ou `503` em cerca de 10% das chamadas (falha simulada do banco central) |
| `GET` | `/pix/{id}` | `200` com o pagamento, ou `404` se o id não existir |
| `GET` | `/saude` | `{"status": "ok"}`. Não gera traces, porque health checks são excluídos da instrumentação. |

Os pagamentos ficam em memória e somem quando a aplicação reinicia.

## Portas

| Serviço | Porta no host | Uso |
|---|---|---|
| App PIX | 8000 | A API e a documentação em `/docs` |
| otel-collector | 4317 (gRPC) e 4318 (HTTP) | Recebe OTLP da aplicação |
| Prometheus | 9090 | Consulta de métricas e tela própria |
| Tempo | 3200 | Consulta de traces |
| Loki | 3100 | Consulta de logs |
| Grafana | 3000 | Visualização |

Dentro da rede do Compose, os serviços se encontram pelo nome (`prometheus:9090`, `tempo:4317`, `loki:3100`). A porta 4317 do Tempo não é publicada no host, porque só o collector escreve nele.

## Telemetria gerada

| Sinal | Nome | Detalhe |
|---|---|---|
| Trace | `POST /pix` | Criado automaticamente pelo `FastAPIInstrumentor` |
| Trace | `consultar_banco_central` | Span filho, criado manualmente. Fica marcado como erro quando o banco central falha. |
| Métrica | `pix_requisicoes` | Counter com o atributo `resultado` (`sucesso` ou `falha`). No Prometheus aparece como `pix_requisicoes_total`. |
| Métrica | `pix_banco_central_duracao` | Histogram em segundos, para calcular p95 e p99 |
| Métrica | `http.server.*` | Métricas HTTP automáticas |
| Log | `pix criado`, `falha ao consultar banco central`, `pix nao encontrado` | Cada log leva o `trace_id` do span ativo |

Duas regras seguidas no código:

- A chave PIX (CPF, e-mail ou telefone) não entra em nenhum span, métrica ou log, por ser dado pessoal.
- Valores únicos como `pix.id` ficam em spans e logs, nunca em atributos de métrica nem em labels do Loki, para não explodir a cardinalidade.

## Como rodar

Requisitos: Python 3.10 ou mais novo e Docker. Os comandos abaixo são para Linux ou WSL.

**1. Instalar as dependências**

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

**2. Subir a pilha de observabilidade**

```bash
docker compose config --quiet && echo "compose ok"
docker compose up -d
docker compose ps
```

Os 5 serviços devem aparecer como `Up`. Para confirmar que cada backend está pronto:

```bash
curl -s localhost:9090/-/ready; echo
curl -s localhost:3200/ready; echo
curl -s localhost:3100/ready; echo
curl -s localhost:3000/api/health; echo
```

**3. Subir a API** (terminal 1)

```bash
source .venv/bin/activate
uvicorn main:app --reload --port 8000
```

**4. Gerar tráfego** (terminal 2)

```bash
source .venv/bin/activate
python carga.py
```

**5. Abrir o Grafana** em `http://localhost:3000` e ir em **Explore**. O acesso é anônimo, com permissão de administrador, e serve só para estudo.

**Para desligar:** `docker compose down`. Para apagar também os traces guardados, use `docker compose down -v`.

## Consultas úteis

**Prometheus (PromQL)**

```promql
# PIX por segundo, separados por resultado
sum by (resultado) (rate(pix_requisicoes_total[1m]))

# Taxa de erro (deve ficar perto de 0.10)
sum(rate(pix_requisicoes_total{resultado="falha"}[5m])) / sum(rate(pix_requisicoes_total[5m]))
```

**Tempo (TraceQL)**

```
{ resource.service.name = "servico-pix" && status = error }
```

**Loki (LogQL)**

```logql
{service_name="servico-pix"}
{service_name="servico-pix"} |= "falha"
```

**Correlação:** num trace aberto no Tempo, o botão **Logs for this trace** busca no Loki os logs com o mesmo `trace_id`. No sentido contrário, o campo `trace_id` de um log leva ao trace no Tempo.

## Problemas comuns

| Sintoma | Causa | Solução |
|---|---|---|
| `not a directory` ao subir um contêiner | O Docker rodou antes de o arquivo montado existir e criou uma pasta com esse nome | Apague a pasta, crie o arquivo e suba de novo. Confira com `ls -la` antes. |
| Um serviço fica `Exited` no `docker compose ps` | O programa recusou a própria configuração | Veja o motivo com `docker compose logs nome-do-servico` |
| `field X already set` ou erro de YAML | Conteúdo colado duas vezes ou indentação errada | Confira com `cat` e `grep -c` antes de subir |
| Loki responde `Ingester not ready` | Ele espera 15 segundos de propósito antes de ficar pronto | Espere e consulte de novo |
| `Failed to export` na API | O collector não está rodando | Suba a pilha antes da API |
| `Address already in use` | Outra instância já ocupa a porta 8000 | Encerre a instância anterior |
| Gráfico vazio no Grafana | Nome da métrica diferente, ou dados ainda não chegaram | Espere 30 segundos e procure o nome no **Metrics browser** |

## Stack

Python, FastAPI, OpenTelemetry SDK, OpenTelemetry Collector Contrib, Prometheus, Grafana Tempo, Grafana Loki, Grafana e Docker Compose.
