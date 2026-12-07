import asyncio
import logging
import os
import random
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from opentelemetry import metrics, trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from pydantic import BaseModel, Field

from telemetria import configurar_telemetria

telemetria = configurar_telemetria("servico-pix")
tracer = trace.get_tracer("pix")
meter = metrics.get_meter("pix")
logger = logging.getLogger("pix")
STATIC_DIR = Path(__file__).parent / "static"

pix_total = meter.create_counter(
    "pix_requisicoes",
    unit="1",
    description="Tentativas de criar PIX, por resultado",
)
duracao_bc = meter.create_histogram(
    "pix_banco_central_duracao",
    unit="s",
    description="Tempo de resposta do banco central",
)

COMPONENTES_ARQUITETURA = (
    {
        "id": "gateway-metrics",
        "nome": "Gateway métricas",
        "papel": "Gateway",
        "sinal": "metrics",
        "url": "http://gateway-metrics:13133/",
    },
    {
        "id": "gateway-traces",
        "nome": "Gateway traces",
        "papel": "Gateway",
        "sinal": "traces",
        "url": "http://gateway-traces:13133/",
    },
    {
        "id": "gateway-logs",
        "nome": "Gateway logs",
        "papel": "Gateway",
        "sinal": "logs",
        "url": "http://gateway-logs:13133/",
    },
    {
        "id": "worker-metrics-1",
        "nome": "Worker métricas 1",
        "papel": "Worker",
        "sinal": "metrics",
        "url": "http://worker-metrics-1.:13133/",
    },
    {
        "id": "worker-metrics-2",
        "nome": "Worker métricas 2",
        "papel": "Worker",
        "sinal": "metrics",
        "url": "http://worker-metrics-2.:13133/",
    },
    {
        "id": "worker-traces-1",
        "nome": "Worker traces 1",
        "papel": "Worker",
        "sinal": "traces",
        "url": "http://worker-traces-1.:13133/",
    },
    {
        "id": "worker-traces-2",
        "nome": "Worker traces 2",
        "papel": "Worker",
        "sinal": "traces",
        "url": "http://worker-traces-2.:13133/",
    },
    {
        "id": "worker-logs-1",
        "nome": "Worker logs 1",
        "papel": "Worker",
        "sinal": "logs",
        "url": "http://worker-logs-1.:13133/",
    },
    {
        "id": "worker-logs-2",
        "nome": "Worker logs 2",
        "papel": "Worker",
        "sinal": "logs",
        "url": "http://worker-logs-2.:13133/",
    },
    {
        "id": "prometheus",
        "nome": "Prometheus",
        "papel": "Backend de métricas",
        "sinal": "metrics",
        "url": "http://prometheus:9090/-/ready",
    },
    {
        "id": "tempo",
        "nome": "Tempo",
        "papel": "Backend de traces",
        "sinal": "traces",
        "url": "http://tempo:3200/ready",
    },
    {
        "id": "loki",
        "nome": "Loki",
        "papel": "Backend de logs",
        "sinal": "logs",
        "url": "http://loki:3100/ready",
    },
    {
        "id": "grafana",
        "nome": "Grafana",
        "papel": "Visualização",
        "sinal": "all",
        "url": "http://grafana:3000/api/health",
    },
)


def taxa_falha() -> float:
    valor = float(os.getenv("PIX_FAILURE_RATE", "0.10"))
    return min(max(valor, 0.0), 1.0)


def faixa_valor(valor: float) -> str:
    """Evita colocar o valor financeiro exato na telemetria."""
    if valor <= 50:
        return "ate_50"
    if valor <= 200:
        return "51_a_200"
    return "acima_200"


@asynccontextmanager
async def lifespan(_: FastAPI):
    async def flush_periodicamente() -> None:
        while True:
            await asyncio.sleep(2)
            await asyncio.to_thread(telemetria.force_flush)

    tarefa_flush = asyncio.create_task(flush_periodicamente())
    try:
        yield
    finally:
        tarefa_flush.cancel()
        try:
            await tarefa_flush
        except asyncio.CancelledError:
            pass
        telemetria.force_flush()
        telemetria.shutdown()


app = FastAPI(title="Servico PIX", version="1.0.0", lifespan=lifespan)
FastAPIInstrumentor.instrument_app(app, excluded_urls="saude,arquitetura,metrics")

pagamentos: dict[str, dict] = {}


class PixRequest(BaseModel):
    chave: str
    valor: float = Field(gt=0)


def consultar_banco_central(_chave: str) -> None:
    with tracer.start_as_current_span("consultar_banco_central") as span:
        span.set_attribute("pix.destino", "banco_central")
        inicio = time.perf_counter()
        resultado = "sucesso"
        try:
            time.sleep(random.uniform(0.05, 0.4))
            if random.random() < taxa_falha():
                raise RuntimeError("timeout no banco central")
        except RuntimeError:
            resultado = "falha"
            raise
        finally:
            duracao_bc.record(
                time.perf_counter() - inicio,
                {"resultado": resultado},
            )


@app.post("/pix", status_code=201)
def criar_pix(req: PixRequest):
    span = trace.get_current_span()
    span.set_attribute("pix.faixa_valor", faixa_valor(req.valor))

    try:
        consultar_banco_central(req.chave)
    except RuntimeError as erro:
        pix_total.add(1, {"resultado": "falha"})
        logger.error("falha ao consultar banco central: %s", erro)
        raise HTTPException(
            status_code=503, detail="banco central indisponivel"
        ) from erro

    pix_id = str(uuid.uuid4())
    pagamentos[pix_id] = {
        "id": pix_id,
        "chave": req.chave,
        "valor": req.valor,
    }
    span.set_attribute("pix.id", pix_id)
    pix_total.add(1, {"resultado": "sucesso"})
    logger.info("pix criado", extra={"pix.id": pix_id})
    return pagamentos[pix_id]


@app.get("/pix/{pix_id}")
def buscar_pix(pix_id: str):
    if pix_id not in pagamentos:
        logger.warning("pix nao encontrado", extra={"pix.id": pix_id})
        raise HTTPException(status_code=404, detail="pix nao encontrado")
    return pagamentos[pix_id]


async def probe_componente(
    cliente: httpx.AsyncClient, componente: dict[str, str]
) -> dict[str, Any]:
    inicio = time.perf_counter()
    try:
        resposta = await cliente.get(componente["url"])
        latencia_ms = round((time.perf_counter() - inicio) * 1000, 1)
        saudavel = 200 <= resposta.status_code < 300
        return {
            **componente,
            "state": "healthy" if saudavel else "down",
            "probe_ms": latencia_ms,
            "detail": (
                "Disponível"
                if saudavel
                else f"HTTP {resposta.status_code}: {resposta.text[:100]}"
            ),
        }
    except httpx.HTTPError as erro:
        return {
            **componente,
            "state": "down",
            "probe_ms": None,
            "detail": f"{type(erro).__name__}: {erro}",
        }


async def coletar_probes() -> list[dict[str, Any]]:
    timeout = httpx.Timeout(2.0, connect=1.0)
    async with httpx.AsyncClient(timeout=timeout) as cliente:
        return list(
            await asyncio.gather(
                *(probe_componente(cliente, componente) for componente in COMPONENTES_ARQUITETURA)
            )
        )


async def consulta_prometheus(
    cliente: httpx.AsyncClient, consulta: str
) -> float | None:
    try:
        resposta = await cliente.get(
            "http://prometheus:9090/api/v1/query",
            params={"query": consulta},
        )
        resposta.raise_for_status()
        resultado = resposta.json()["data"]["result"]
        if not resultado:
            return None
        return float(resultado[0]["value"][1])
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return None


async def alertas_prometheus(cliente: httpx.AsyncClient) -> list[dict[str, str]]:
    try:
        resposta = await cliente.get("http://prometheus:9090/api/v1/alerts")
        resposta.raise_for_status()
        alertas = resposta.json()["data"]["alerts"]
        return [
            {
                "name": alerta["labels"].get("alertname", "alerta-sem-nome"),
                "state": alerta.get("state", "unknown"),
                "severity": alerta["labels"].get("severity", "unknown"),
                "description": alerta["annotations"].get(
                    "description", alerta["annotations"].get("summary", "")
                ),
            }
            for alerta in alertas
            if alerta.get("state") in {"pending", "firing"}
        ]
    except (httpx.HTTPError, KeyError, TypeError):
        return [
            {
                "name": "Prometheus indisponível",
                "state": "unknown",
                "severity": "warning",
                "description": "Não foi possível consultar regras e alertas.",
            }
        ]


@app.get("/arquitetura", include_in_schema=False)
async def arquitetura_animada() -> FileResponse:
    return FileResponse(STATIC_DIR / "arquitetura.html")


@app.get("/api/arquitetura/status", include_in_schema=False)
async def status_arquitetura() -> dict[str, Any]:
    timeout = httpx.Timeout(2.0, connect=1.0)
    async with httpx.AsyncClient(timeout=timeout) as cliente:
        probes = await coletar_probes()
        sucesso_rps, falha_rps, p95_bc, alertas = await asyncio.gather(
            consulta_prometheus(
                cliente,
                'sum(rate(pix_requisicoes_total{resultado="sucesso"}[1m]))',
            ),
            consulta_prometheus(
                cliente,
                'sum(rate(pix_requisicoes_total{resultado="falha"}[1m]))',
            ),
            consulta_prometheus(
                cliente,
                "histogram_quantile(0.95, sum by (le) (rate(pix_banco_central_duracao_seconds_bucket[5m])))",
            ),
            alertas_prometheus(cliente),
        )

    taxa_erro = None
    if sucesso_rps is not None and falha_rps is not None:
        total = sucesso_rps + falha_rps
        taxa_erro = falha_rps / total if total else 0.0

    componentes = [
        {
            "id": "app",
            "nome": "App PIX",
            "papel": "Aplicação",
            "sinal": "all",
            "state": "healthy",
            "probe_ms": 0,
            "detail": "Esta página está sendo servida pela aplicação.",
        },
        *probes,
    ]
    indisponiveis = [item for item in componentes if item["state"] == "down"]
    sistema_state = "down" if indisponiveis else "healthy"
    if sistema_state == "healthy" and any(
        alerta["state"] == "firing" for alerta in alertas
    ):
        sistema_state = "degraded"

    tem_trafego = (sucesso_rps or 0) + (falha_rps or 0) > 0
    fluxos = [
        {
            "signal": "metrics",
            "rate": (sucesso_rps or 0) + (falha_rps or 0),
            "state": "flowing" if tem_trafego else "idle",
            "note": "Taxa observada no Prometheus.",
        },
        {
            "signal": "traces",
            "rate": (sucesso_rps or 0) + (falha_rps or 0),
            "state": "sampled" if tem_trafego else "idle",
            "note": "Erros e traces lentos são mantidos; sucessos rápidos são amostrados.",
        },
        {
            "signal": "logs",
            "rate": (sucesso_rps or 0) + (falha_rps or 0),
            "state": "flowing" if tem_trafego else "idle",
            "note": "Taxa inferida das requisições; disponibilidade confirmada por probes.",
        },
    ]

    return {
        "generated_at": time.time(),
        "refresh_seconds": 5,
        "system_state": sistema_state,
        "components": componentes,
        "flows": fluxos,
        "metrics": {
            "success_rps": sucesso_rps,
            "failure_rps": falha_rps,
            "error_rate": taxa_erro,
            "bank_central_p95_seconds": p95_bc,
        },
        "alerts": alertas,
        "limitations": [
            "Verde significa que o probe respondeu agora; não prova entrega fim a fim de cada evento.",
            "Traces usam tail sampling: nem todo sucesso rápido aparece no Tempo.",
        ],
    }


@app.get("/metrics", include_in_schema=False)
async def metricas_topologia() -> PlainTextResponse:
    """Expõe saúde da topologia para histórico e painéis no Prometheus."""
    probes = await coletar_probes()
    componentes = [
        {
            "id": "app",
            "nome": "App PIX",
            "papel": "Aplicação",
            "sinal": "all",
            "state": "healthy",
            "probe_ms": 0,
        },
        *probes,
    ]
    linhas = [
        "# HELP pix_architecture_component_up Estado do último probe da arquitetura.",
        "# TYPE pix_architecture_component_up gauge",
        "# HELP pix_architecture_component_probe_seconds Duração do último probe em segundos.",
        "# TYPE pix_architecture_component_probe_seconds gauge",
    ]
    for componente in componentes:
        labels = (
            f'component="{componente["id"]}",'
            f'role="{componente["papel"]}",'
            f'signal="{componente["sinal"]}"'
        )
        up = 1 if componente["state"] == "healthy" else 0
        probe_seconds = (componente["probe_ms"] or 0) / 1000
        linhas.append(f"pix_architecture_component_up{{{labels}}} {up}")
        linhas.append(
            f"pix_architecture_component_probe_seconds{{{labels}}} {probe_seconds:.6f}"
        )
    return PlainTextResponse("\n".join(linhas) + "\n", media_type="text/plain")


@app.get("/saude")
def saude():
    return {"status": "ok"}
