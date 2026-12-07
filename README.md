# PIX Observabilidade com OpenTelemetry

Projeto prático de observabilidade para uma API PIX simulada. A aplicação gera métricas, traces e logs com OpenTelemetry; a telemetria passa por gateways e workers separados por sinal; Prometheus, Tempo e Loki armazenam os dados; Grafana correlaciona e visualiza tudo.

> Ambiente local de aprendizado. A topologia reproduz princípios de produção, mas não deve ser exposta publicamente sem autenticação, TLS, gestão de segredos e controles de acesso.

## Resultado final

```mermaid
flowchart LR
    CARGA["load-generator"] --> APP["App PIX\nFastAPI + SDK OTel"]

    APP -- "métricas OTLP" --> GM["gateway-metrics\n:4317"]
    APP -- "traces OTLP" --> GT["gateway-traces\n:4327 no host"]
    APP -- "logs OTLP" --> GL["gateway-logs\n:4337 no host"]

    GM --> WM1["worker-metrics-1"] & WM2["worker-metrics-2"]
    GT -- "afinidade por trace_id" --> WT1["worker-traces-1"] & WT2["worker-traces-2"]
    GL -- "afinidade por trace_id" --> WL1["worker-logs-1"] & WL2["worker-logs-2"]

    WM1 & WM2 --> PROM[("Prometheus")]
    WT1 & WT2 --> TEMPO[("Tempo")]
    WL1 & WL2 --> LOKI[("Loki")]
    PROM & TEMPO & LOKI --> GRAF["Grafana"]
```

O diagrama Excalidraw com portas está em [`docs/arquitetura-otel.excalidraw`](docs/arquitetura-otel.excalidraw). Abra-o em [excalidraw.com](https://excalidraw.com). A apresentação final está em [`docs/apresentacao-final.html`](docs/apresentacao-final.html) e o guia detalhado em [`docs/guia-didatico.md`](docs/guia-didatico.md).

## O que foi construído

| Camada | Implementação |
|---|---|
| Aplicação | FastAPI com `POST /pix`, `GET /pix/{id}` e `GET /saude` |
| Três sinais | Métricas, traces e logs gerados pelo SDK Python do OpenTelemetry |
| Gateways | Um gateway por sinal, recebendo OTLP gRPC e distribuindo aos workers |
| Workers | Duas réplicas por sinal, com processamento e exportação específicos |
| Resiliência | `memory_limiter`, batch, retry, fila persistente e volumes por Collector |
| Traces | Tail sampling: 100% dos erros, 100% acima de 300 ms e 20% dos sucessos rápidos |
| Backends | Prometheus, Tempo e Loki com persistência local e retenção de 7 dias |
| Grafana | Datasources, dashboard RED e correlação trace ↔ log provisionados por YAML |
| Alertas | Taxa de erro acima de 20% por 2 min e ausência de telemetria por 5 min |
| Operação | Runbook, verificador de saúde e testes controlados de alerta/failover |

## Estrutura

```text
.
├── main.py                         # API PIX e telemetria de negócio
├── telemetria.py                   # Providers, exporters, buckets e flush
├── carga.py                        # Gerador de carga configurável
├── Dockerfile                      # Empacota app e gerador
├── docker-compose.yml              # Topologia completa
├── otel/
│   ├── gateway-*.yaml              # Um gateway por sinal
│   └── worker-*.yaml               # Processamento e exportação por sinal
├── prometheus/
│   ├── prometheus.yml
│   └── alerts.yml
├── tempo/tempo.yaml
├── loki/loki.yaml
├── grafana/
│   ├── datasources.yaml
│   ├── dashboards/pix-red.json
│   └── provisioning/dashboards/dashboards.yaml
├── scripts/verify_stack.py
└── docs/
    ├── arquitetura-otel.excalidraw
    └── runbook.md
```

## Fundamentos aplicados

### Métricas, traces e logs

| Sinal | Pergunta | Implementação no PIX |
|---|---|---|
| Métrica | Quanto acontece? | `pix_requisicoes_total`, taxa de erro e p95 |
| Trace | Onde a requisição gastou tempo ou falhou? | `POST /pix` e `consultar_banco_central` |
| Log | Por que aconteceu? | `pix criado` e `falha ao consultar banco central` |

O Grafana permite navegar de uma métrica para um trace e do trace para o log. O `trace_id` liga logs e traces em ambos os sentidos.

### Por que separar gateways e workers?

- Logs podem ter muito mais volume que métricas. A separação evita que um sinal atrase os outros.
- Cada sinal escala e tem política própria. O worker de traces usa `tail_sampling`; métricas e logs não.
- Dois workers por sinal diminuem o impacto da indisponibilidade de uma réplica.
- Gateways concentram roteamento; workers concentram processamento e exportação.

### Decisões de segurança e custo

- A chave PIX nunca entra na telemetria.
- O valor financeiro exato não entra no trace. A aplicação registra apenas `pix.faixa_valor`.
- `pix.id`, `trace_id` e `span_id` não viram labels de métrica nem labels indexados do Loki. Eles ficam como atributos ou metadados estruturados para evitar alta cardinalidade.
- Só as portas de estudo são publicadas em `127.0.0.1`; workers e portas internas de ingestão dos backends ficam na rede Docker.

## Como executar

### Pré-requisitos

- Docker Desktop com integração WSL.
- Python 3.10+ apenas se você quiser executar a app fora do Docker. A topologia completa já contém a app no Compose.

### Iniciar

```bash
docker compose config --quiet
docker compose up -d --build
docker compose ps
python3 scripts/verify_stack.py
```

Acesse:

| Serviço | URL |
|---|---|
| API e Swagger | http://localhost:8000/docs |
| Grafana | http://localhost:3000 |
| Arquitetura ao vivo | http://localhost:8000/arquitetura |
| Dashboard RED | http://localhost:3000/d/pix-red/pix-red-e-correlacao |
| Prometheus | http://localhost:9090 |
| Tempo | http://localhost:3200 |
| Loki | http://localhost:3100 |

### Gerar tráfego

```bash
# Carga contínua: pare com docker compose --profile load stop load-generator
docker compose --profile load up -d load-generator

# Carga limitada a 60 segundos
LOAD_DURATION_SECONDS=60 docker compose --profile load up -d --force-recreate load-generator

docker compose logs -f load-generator
```

### Parar

```bash
# Preserva volumes e dados
docker compose down

# Remove também todos os dados locais
docker compose down -v
```

## Arquitetura ao vivo

A aplicação também expõe uma visualização em `http://localhost:8000/arquitetura`.

A página consulta `GET /api/arquitetura/status` a cada cinco segundos. Os botões **Enviar 1 PIX** e **Gerar 10 PIX** chamam o `POST /pix` real da aplicação e mostram o resultado do lote antes de atualizar os sinais consolidados.

- saúde individual da app, gateways, workers e backends;
- latência de cada probe ao selecionar um nó;
- visão interna do componente selecionado, incluindo as etapas do pipeline;
- botões para abrir o dashboard de arquitetura, dashboard RED, Swagger e a interface do backend correspondente;
- taxa de sucesso/falha, taxa de erro e p95 do banco central, consultados no Prometheus;
- alertas `pending` ou `firing` do Prometheus;
- linhas tracejadas e nó vermelho quando uma réplica falha.

O painel é intencionalmente honesto: um nó verde significa que o probe respondeu naquele instante, não que cada evento chegou ao backend. Também declara que traces são amostrados pelo tail sampling.

A linguagem visual foi inspirada no conceito de nós, arestas e pacotes animados do [Open Labs](https://github.com/CabriniJr/open-labs), mas foi implementada do zero para esta topologia e seus dados reais.

## Dashboard RED

O dashboard `PIX — RED e correlação` já é provisionado no Grafana e contém:

- taxa de erro;
- PIX por segundo, separados por `sucesso` e `falha`;
- p95 da chamada ao banco central;
- p95 HTTP por rota;
- logs de falha do Loki;
- alertas ativos e total de tentativas.

Consultas úteis:

```promql
# Vazão por resultado
sum by (resultado) (rate(pix_requisicoes_total[1m]))

# Taxa de erro
sum(rate(pix_requisicoes_total{resultado="falha"}[5m]))
/
clamp_min(sum(rate(pix_requisicoes_total[5m])), 0.000001)

# p95 da chamada simulada ao banco central
histogram_quantile(
  0.95,
  sum by (le) (rate(pix_banco_central_duracao_seconds_bucket[5m]))
)
```

```traceql
{ resource.service.name = "servico-pix" && status = error }
```

```logql
{service_name="servico-pix"} |= "falha"
```

## Dashboard de arquitetura

O dashboard `PIX — Arquitetura ao vivo` está em:

```text
http://localhost:3000/d/pix-architecture-live/pix-arquitetura-ao-vivo
```

Ele mantém histórico de saúde dos 14 componentes no Prometheus, mostra o tempo de probe de cada um e traz links para a arquitetura animada, dashboard RED, Prometheus, Tempo e Loki.

## Alertas e testes

As regras estão em `prometheus/alerts.yml`.

| Regra | Condição |
|---|---|
| `PixHighErrorRate` | Falhas acima de 20% por 2 minutos |
| `PixTelemetryMissing` | Ausência de `pix_requisicoes_total` por 5 minutos |

O alerta de erro foi validado com um incidente controlado de 100% de falha. Ele entrou em estado `firing` com valor `1.0`; ao final a aplicação foi restaurada para 10% de falha simulada.

O teste de failover também foi executado: um worker de logs foi parado por 25 segundos e restaurado. A API permaneceu saudável, a métrica total cresceu de 432 para 610 e os logs voltaram a aparecer após a réplica retornar.

Consulte [`docs/runbook.md`](docs/runbook.md) para os comandos detalhados de operação e recuperação.

## Limitações e caminho para produção

| Local | Produção |
|---|---|
| Docker Compose | Kubernetes ou orquestrador equivalente |
| Lista estática de workers | Descoberta dinâmica via Service/EndpointSlice ou DNS de serviço headless |
| Prometheus local | Mimir, Thanos ou Prometheus distribuído |
| Tempo e Loki em disco local | Armazenamento de objetos, como S3 ou GCS |
| Grafana anônimo | SSO, RBAC, TLS e segregação por time |
| Imagens fixadas por tag | Tags imutáveis/digests e processo de atualização controlada |

O componente `load_balancing` do Collector 0.166.0 é Beta para traces e logs, mas Alpha para métricas. A topologia é adequada para estudo e demonstração; antes de produção, valide esse componente na versão escolhida ou use um balanceador dedicado para métricas.

## Referências

- [OpenTelemetry Collector: Load Balancing Exporter](https://github.com/open-telemetry/opentelemetry-collector-contrib/tree/main/exporter/loadbalancingexporter)
- [OpenTelemetry Collector: Tail Sampling Processor](https://github.com/open-telemetry/opentelemetry-collector-contrib/tree/main/processor/tailsamplingprocessor)
- [Prometheus: ingestão OTLP](https://prometheus.io/docs/guides/opentelemetry/)
- [Loki: logs OpenTelemetry](https://grafana.com/docs/loki/latest/send-data/otel/)
- [Grafana: provisioning de alertas](https://grafana.com/docs/grafana/latest/alerting/set-up/provision-alerting-resources/file-provisioning/)
