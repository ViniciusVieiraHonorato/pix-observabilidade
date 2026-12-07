# Runbook de operação local

Este documento descreve como operar, validar e recuperar a pilha de observabilidade PIX em Docker Compose.

## Topologia

```text
App PIX
  ├─ métricas → gateway-metrics → worker-metrics-1 | worker-metrics-2 → Prometheus
  ├─ traces   → gateway-traces   → worker-traces-1 | worker-traces-2 → Tempo
  └─ logs     → gateway-logs     → worker-logs-1   | worker-logs-2   → Loki

Prometheus + Tempo + Loki → Grafana
```

Cada gateway recebe um único tipo de sinal. Os workers processam e exportam apenas esse sinal.

- **Traces:** o gateway usa `traceID` como chave. Todos os spans do mesmo trace chegam ao mesmo worker, requisito para o `tail_sampling`.
- **Logs:** usam `traceID` quando disponível, preservando a afinidade entre log e trace.
- **Métricas:** usam o nome da métrica como chave. Isso evita que os pontos de uma mesma série sejam divididos entre workers de forma arbitrária.

## Comandos do dia a dia

Na raiz do projeto:

```bash
# Validar o Compose sem iniciar nada
docker compose config --quiet

# Construir a aplicação e iniciar a pilha
docker compose up -d --build

# Ver o estado dos serviços
docker compose ps

# Gerar carga por 60 segundos
LOAD_DURATION_SECONDS=60 docker compose --profile load up -d --force-recreate load-generator

# Acompanhar o resumo do gerador
docker compose logs -f load-generator

# Desligar contêineres, preservando dados
docker compose down

# Apagar contêineres e volumes, inclusive dados locais
docker compose down -v
```

## Endpoints de saúde

| Componente | Endpoint | Finalidade |
|---|---|---|
| App | `http://localhost:8000/saude` | Saúde da API |
| Gateway de métricas | `http://localhost:13133/` | Saúde do Collector |
| Gateway de traces | `http://localhost:13134/` | Saúde do Collector |
| Gateway de logs | `http://localhost:13135/` | Saúde do Collector |
| Prometheus | `http://localhost:9090/-/ready` | Pronto para consultas e OTLP |
| Tempo | `http://localhost:3200/ready` | Pronto para traces |
| Loki | `http://localhost:3100/ready` | Pronto para logs |
| Grafana | `http://localhost:3000/api/health` | Banco interno do Grafana |
| Arquitetura animada | `http://localhost:8000/arquitetura` | Saúde visual e sinais ao vivo |

Verificação rápida:

```bash
curl -fsS localhost:8000/saude; echo
curl -fsS localhost:13133/; echo
curl -fsS localhost:13134/; echo
curl -fsS localhost:13135/; echo
curl -fsS localhost:9090/-/ready; echo
curl -fsS localhost:3200/ready; echo
curl -fsS localhost:3100/ready; echo
curl -fsS localhost:3000/api/health; echo
```

## Dashboard e investigações

Abra `http://localhost:3000/d/pix-red/pix-red-e-correlacao`.

O dashboard mostra o modelo RED:

- **Rate:** PIX por segundo.
- **Errors:** taxa de erro e logs de falha.
- **Duration:** p95 HTTP e p95 do banco central.

Fluxo de investigação:

1. A taxa de erro sobe no painel.
2. Abra um trace no Tempo e localize o span mais lento ou com erro.
3. Use **Logs for this trace** para chegar aos logs do mesmo `trace_id`.
4. No sentido inverso, abra um log no Loki e use o link `trace_id` para abrir o trace no Tempo.

## Alertas

As regras ficam em `prometheus/alerts.yml`.

| Regra | Condição | Objetivo |
|---|---|---|
| `PixHighErrorRate` | 5xx acima de 20% por 2 minutos | Detectar incidente funcional sem alertar pela falha simulada normal de 10% |
| `PixTelemetryMissing` | Nenhuma métrica PIX por 5 minutos | Detectar quebra na aplicação ou no pipeline |

Para visualizar regras e alertas:

```bash
curl -s http://localhost:9090/api/v1/rules | python3 -m json.tool
curl -s http://localhost:9090/api/v1/alerts | python3 -m json.tool
```

### Teste controlado de alerta

> Execute somente no ambiente local. Este teste recria a aplicação com 100% de falha e a restaura para 10% ao fim.

```bash
PIX_FAILURE_RATE=1 docker compose up -d --force-recreate app
PIX_FAILURE_RATE=1 LOAD_DURATION_SECONDS=180 docker compose --profile load up -d --force-recreate load-generator
# espere aproximadamente 3 minutos
curl -s http://localhost:9090/api/v1/alerts | python3 -m json.tool
PIX_FAILURE_RATE=0.10 docker compose up -d --force-recreate app
```

## Teste de redundância

Este teste derruba temporariamente um worker de logs. A aplicação e os outros sinais devem continuar disponíveis. As filas persistentes do gateway e dos workers retêm itens enquanto o worker volta.

```bash
# Inicie carga em outro terminal ou use o profile
LOAD_DURATION_SECONDS=75 docker compose --profile load up -d --force-recreate load-generator

# Pare somente uma réplica
docker stop app-worker-logs-1-1
sleep 25

# Restaure a réplica
docker start app-worker-logs-1-1

# Confirme a API e os logs
curl -fsS localhost:8000/saude
```

No ambiente validado, a API continuou saudável e a métrica total subiu de 432 para 610 enquanto um worker de logs ficou parado. Os logs voltaram a aparecer após a réplica retornar.

## Arquitetura animada

Abra `http://localhost:8000/arquitetura` para acompanhar os 14 componentes da topologia. A página consulta um snapshot a cada cinco segundos e:

- anima métricas, traces e logs quando há tráfego observado;
- muda o nó para vermelho e as arestas relacionadas para tracejado quando uma sonda falha;
- mostra latência, última resposta e mensagem de erro ao selecionar um nó;
- apresenta alertas ativos e indicadores do Prometheus.

A página não afirma entrega fim a fim somente porque um backend está verde. Ela mostra essa limitação explicitamente e destaca que o tail sampling pode descartar sucessos rápidos.

## Recuperação

| Sintoma | Diagnóstico | Ação |
|---|---|---|
| Worker em `Restarting` | `docker compose logs worker-traces-1` | Verifique a configuração e as permissões de `/var/lib/otelcol`. O inicializador `otel-storage-init` deve concluir com código 0. |
| Gateway não aceita dados | Consulte os endpoints 13133–13135 | Verifique se os dois workers daquele sinal estão em execução e leia `docker compose logs gateway-...`. |
| Nenhum dado no Grafana | Consulte Prometheus, Tempo e Loki diretamente | Verifique o endpoint correto, aguarde o flush de até 2 segundos e gere carga nova. |
| Loki diz `Ingester not ready` | O Loki acabou de iniciar | Aguarde cerca de 15 segundos e repita. |
| Trace não aparece | Verifique o tail sampling | Erros e traces acima de 300 ms são mantidos; só 20% dos sucessos rápidos são mantidos. |
| Porta já está em uso | `docker ps --format '{{.Names}} {{.Ports}}'` | Pare o contêiner antigo que publicou a porta ou ajuste o mapeamento no Compose. |

## Limitações da demonstração

- Este é um ambiente local de estudo. O Grafana usa acesso anônimo de administrador e não deve ser exposto em rede compartilhada.
- Prometheus, Tempo e Loki usam armazenamento local. Em produção, use armazenamento de objetos e serviços distribuídos, como Mimir para métricas.
- A versão do `load_balancing` para métricas no Collector 0.166.0 é Alpha. A topologia serve para aprendizado e deve ser reavaliada antes de produção.
- O resolver dos gateways usa uma lista estática de workers neste ambiente. Em Kubernetes, substitua-o por discovery de Service/EndpointSlice ou DNS de um serviço headless.
