# Guia didático: da API ao Grafana

Este guia explica a arquitetura como uma sequência de responsabilidades. A ideia central é simples: **a aplicação descreve o que aconteceu; a plataforma decide como transportar, processar, guardar e consultar essa informação.**

## 1. A aplicação

A API é uma simulação de PIX. Ela cria pagamentos, consulta um banco central lento e falha em aproximadamente 10% das chamadas.

O código gera três sinais:

- **Métrica:** `pix_requisicoes` conta sucesso e falha. É usada para taxa de erro.
- **Trace:** o span HTTP é criado automaticamente; `consultar_banco_central` é um span manual, filho do HTTP.
- **Log:** registra a decisão humana legível, como o timeout.

A aplicação não envia dado pessoal para a telemetria. A chave PIX não aparece. O valor financeiro virou uma faixa (`ate_50`, `51_a_200`, `acima_200`) no trace. O identificador do PIX aparece somente em spans e logs, nunca em métricas.

### Por que não usar `pix.id` em uma métrica?

Uma métrica é identificada pelo nome e seus labels. Se cada PIX tivesse um ID diferente, cada requisição criaria uma série nova no Prometheus. Esse crescimento se chama **alta cardinalidade** e consome memória, CPU e armazenamento de forma descontrolada.

## 2. OTLP: a língua comum

OTLP é o protocolo entre a aplicação e o Collector. A API envia:

- métricas para `gateway-metrics`;
- traces para `gateway-traces`;
- logs para `gateway-logs`.

Essa separação fica em variáveis de ambiente. O código não precisa mudar quando os gateways mudam de endereço ou quando o backend final é substituído.

## 3. Gateways

Um gateway é um Collector que recebe telemetria da aplicação e a encaminha aos workers. Ele não conhece detalhes de negócio; sua responsabilidade é proteger e distribuir o fluxo.

Cada gateway possui:

- `memory_limiter`: evita queda por consumo de memória;
- `batch`: agrupa eventos;
- `retry_on_failure`: tenta novamente falhas transitórias;
- `sending_queue` com `file_storage`: preserva itens em volume local enquanto o destino está indisponível;
- `load_balancing`: escolhe um worker.

### Por que três gateways?

Porque os sinais têm perfis diferentes. Logs costumam ser volumosos. Traces têm uma árvore de spans e podem usar sampling. Métricas são agregadas no tempo. Um pico de logs não deve atrasar métricas usadas por alertas.

## 4. Workers

Há dois workers por sinal. Um worker recebe um tipo de telemetria, processa e exporta para o backend correto.

| Worker | Destino | Política especial |
|---|---|---|
| `worker-metrics-*` | Prometheus | Exporta OTLP HTTP |
| `worker-traces-*` | Tempo | Faz tail sampling |
| `worker-logs-*` | Loki | Preserva logs e metadados estruturados |

Dois workers não significam que cada evento é duplicado. O gateway escolhe uma réplica usando hash consistente. O objetivo é distribuir carga e ter uma alternativa quando uma réplica volta ou é substituída.

## 5. Afinidade por trace ID

Tail sampling só decide depois de ver o trace inteiro. Se os spans de um trace fossem enviados aleatoriamente a dois workers, cada worker veria apenas uma parte e poderia tomar uma decisão errada.

Por isso o gateway de traces usa `traceID` como chave. Todos os spans com o mesmo ID chegam ao mesmo worker. Logs também usam `traceID` quando o campo existe, ajudando a manter a correlação.

## 6. Tail sampling

O worker de traces espera dois segundos antes de decidir. Depois aplica políticas em ordem:

1. mantém 100% dos traces com erro;
2. mantém 100% dos traces com duração acima de 300 ms;
3. mantém 20% dos sucessos rápidos.

O resultado é um compromisso útil: falhas e lentidão continuam investigáveis, enquanto o custo de armazenar sucessos rotineiros diminui.

## 7. Backends

### Prometheus

Guarda séries temporais. Responde perguntas como “qual é a taxa de erro?” ou “qual é o p95?”. O receiver OTLP recebe métricas enviadas pelos workers.

### Tempo

Guarda traces. Um trace mostra a árvore de etapas de uma requisição, sua duração e seus erros.

### Loki

Guarda logs. Ele indexa somente labels de baixa cardinalidade, como `service_name`. `trace_id` e `pix_id` ficam como metadados estruturados, por isso continuam pesquisáveis sem explodir o índice.

## 8. Grafana e correlação

Grafana não guarda a telemetria. Ele consulta os três backends.

O dashboard usa RED:

- **Rate:** PIX por segundo;
- **Errors:** taxa de falha;
- **Duration:** duração p95.

O `trace_id` permite dois atalhos:

- no Tempo, **Logs for this trace** abre os logs do mesmo trace no Loki;
- no Loki, o campo `trace_id` abre o trace no Tempo.

Assim uma investigação começa por um sintoma agregado, encontra a requisição e termina na causa textual.

## 9. Alertas

O projeto alerta quando:

- a taxa de falha passa de 20% por dois minutos;
- a métrica PIX desaparece por cinco minutos.

O primeiro alerta mede impacto. O segundo mede observabilidade: um serviço sem telemetria também é um risco, porque a equipe deixa de enxergar o incidente.

## 10. O que mudou em relação à produção

A arquitetura local prova os mecanismos. Em produção, o mesmo desenho normalmente evolui para:

- Kubernetes em vez de Compose;
- descoberta dinâmica de workers por Service/EndpointSlice;
- S3/GCS para Tempo e Loki;
- Mimir ou Thanos para métricas de grande escala;
- TLS/mTLS entre serviços;
- SSO, RBAC e alertas enviados a canais de operação;
- políticas de retenção, custo e privacidade aprovadas.

A mudança é operacional, não conceitual. A aplicação ainda emite OTLP; gateways ainda roteiam; workers ainda processam; backends ainda armazenam; Grafana ainda correlaciona.
