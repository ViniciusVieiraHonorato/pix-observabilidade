import logging
import random
import time
import uuid

from fastapi import FastAPI, HTTPException
from opentelemetry import metrics, trace
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from pydantic import BaseModel, Field

from telemetria import configurar_telemetria

configurar_telemetria("servico-pix")

tracer = trace.get_tracer("pix")
meter = metrics.get_meter("pix")
logger = logging.getLogger("pix")

# Metricas de negocio
pix_total = meter.create_counter(
    "pix_requisicoes", unit="1", description="Tentativas de criar PIX, por resultado"
)
duracao_bc = meter.create_histogram(
    "pix_banco_central_duracao", unit="s", description="Tempo de resposta do banco central"
)

app = FastAPI(title="Servico PIX")
FastAPIInstrumentor.instrument_app(app, excluded_urls="saude")

pagamentos: dict[str, dict] = {}


class PixRequest(BaseModel):
    chave: str
    valor: float = Field(gt=0)


def consultar_banco_central(chave: str) -> None:
    with tracer.start_as_current_span("consultar_banco_central") as span:
        span.set_attribute("pix.destino", "banco_central")
        inicio = time.perf_counter()
        resultado = "sucesso"
        try:
            time.sleep(random.uniform(0.05, 0.4))
            if random.random() < 0.10:
                raise RuntimeError("timeout no banco central")
        except RuntimeError:
            resultado = "falha"
            raise
        finally:
            duracao_bc.record(time.perf_counter() - inicio, {"resultado": resultado})


@app.post("/pix", status_code=201)
def criar_pix(req: PixRequest):
    span = trace.get_current_span()
    span.set_attribute("pix.valor", req.valor)

    try:
        consultar_banco_central(req.chave)
    except RuntimeError as erro:
        pix_total.add(1, {"resultado": "falha"})
        logger.error("falha ao consultar banco central: %s", erro)
        raise HTTPException(status_code=503, detail="banco central indisponivel")

    pix_id = str(uuid.uuid4())
    pagamentos[pix_id] = {"id": pix_id, "chave": req.chave, "valor": req.valor}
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


@app.get("/saude")
def saude():
    return {"status": "ok"}
