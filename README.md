# PIX Observabilidade

Projeto de estudo de observabilidade com OpenTelemetry. Uma API PIX simulada gera métricas, traces e logs e envia tudo por OTLP para um OpenTelemetry Collector. O objetivo final é chegar a uma arquitetura de larga escala, com gateways por sinal, collectors redundantes e visualização no Grafana.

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

O que já funciona é a primeira etapa do fluxo:

```
carga.py ──HTTP :8000──> App PIX + SDK ──OTLP :4317──> Collector (Docker) ──> terminal (exporter debug)
```

| Etapa | Situação |
|---|---|
| API PIX com falhas e latência simuladas | Pronto |
| Instrumentação com o SDK (traces, métricas e logs) | Pronto |
| Collector simples, com saída no terminal | Pronto |
| Prometheus, Tempo, Loki e Grafana via Docker Compose | Em andamento |
| Gateways por sinal e collectors redundantes | Planejado |
| Larga escala: tail sampling, filas, `memory_limiter` | Planejado |
| Dashboards RED e alertas | Planejado |

## Estrutura

| Arquivo | O que faz |
|---|---|
| `main.py` | A API PIX instrumentada. Cria spans, métricas e logs de negócio. |
| `telemetria.py` | Configura o SDK: Resource, providers, processadores em lote e exporters OTLP. |
| `carga.py` | Gera tráfego contínuo de `POST /pix`. |
| `otel/collector-simples.yaml` | Collector com receiver OTLP, processor `batch` e exporter `debug`. |
| `main_v1_sem_telemetria.py` | A versão da API antes da instrumentação, guardada para comparação. |
| `requirements.txt` | Dependências Python. |

## Endpoints

| Método | Caminho | Resposta |
|---|---|---|
| `POST` | `/pix` | `201` com o pagamento criado, ou `503` em cerca de 10% das chamadas (falha simulada do banco central) |
| `GET` | `/pix/{id}` | `200` com o pagamento, ou `404` se o id não existir |
| `GET` | `/saude` | `{"status": "ok"}`. Não gera traces, porque health checks são excluídos da instrumentação. |

Os pagamentos ficam em memória e somem quando a aplicação reinicia.

## Telemetria gerada

| Sinal | Nome | Detalhe |
|---|---|---|
| Trace | `POST /pix` | Criado automaticamente pelo `FastAPIInstrumentor` |
| Trace | `consultar_banco_central` | Span filho, criado manualmente |
| Métrica | `pix_requisicoes` | Counter com o atributo `resultado` (`sucesso` ou `falha`) |
| Métrica | `pix_banco_central_duracao` | Histogram em segundos, para calcular p95 e p99 |
| Métrica | `http.server.*` | Métricas HTTP automáticas |
| Log | `pix criado`, `falha ao consultar banco central`, `pix nao encontrado` | Cada log leva o `trace_id` do span ativo |

Duas regras seguidas no código:

- A chave PIX (CPF, e-mail ou telefone) não entra em nenhum span, métrica ou log, por ser dado pessoal.
- Valores únicos como `pix.id` ficam em spans e logs, nunca em atributos de métrica, para não explodir a cardinalidade no Prometheus.

## Como rodar

Requisitos: Python 3.10 ou mais novo e Docker. Os comandos abaixo são para Linux ou WSL.

**1. Instalar as dependências**

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

**2. Subir o collector** (terminal 1)

```bash
docker run --rm --name otel-collector -p 4317:4317 -p 4318:4318 \
  -v $(pwd)/otel/collector-simples.yaml:/etc/otelcol-contrib/config.yaml \
  otel/opentelemetry-collector-contrib:latest
```

Espere a mensagem `Everything is ready`.

**3. Subir a API** (terminal 2)

```bash
source .venv/bin/activate
uvicorn main:app --reload --port 8000
```

**4. Gerar tráfego** (terminal 3)

```bash
source .venv/bin/activate
python carga.py
```

Os spans, métricas e logs aparecem no terminal do collector. A documentação interativa da API fica em `http://localhost:8000/docs`.

## Problemas comuns

| Sintoma | Causa | Solução |
|---|---|---|
| `not a directory` ao subir o collector | O `docker run` rodou antes de o YAML existir, e o Docker criou uma pasta com esse nome | Apague a pasta e crie o arquivo antes de rodar o Docker |
| `Failed to export` na API | O collector não está rodando | Suba o collector antes da API |
| `Address already in use` | Outra instância já ocupa a porta 8000 | Encerre a instância anterior |

## Stack

Python, FastAPI, OpenTelemetry SDK, OpenTelemetry Collector Contrib e Docker.
