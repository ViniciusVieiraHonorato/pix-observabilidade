import random
import time
import uuid

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

app = FastAPI(title="Servico PIX")

# "Banco de dados" em memória. Só serve para estudo.
pagamentos: dict[str, dict] = {}

class PixRequest(BaseModel):
    chave: str
    valor: float = Field(gt=0)

def consultar_banco_central(chave: str) -> None:
    """Simula uma chamada externa lenta e instável."""
    time.sleep(random.uniform(0.05, 0.4))
    if random.random() < 0.10:
        raise RuntimeError("timeout no banco central")

@app.post("/pix", status_code=201)
def criar_pix(req: PixRequest):
    try:
        consultar_banco_central(req.chave)
    except RuntimeError:
        raise HTTPException(status_code=503, detail="banco central indisponivel")

    pix_id = str(uuid.uuid4())
    pagamentos[pix_id] = {"id": pix_id, "chave": req.chave, "valor": req.valor}
    return pagamentos[pix_id]

@app.get("/pix/{pix_id}")
def buscar_pix(pix_id: str):
    if pix_id not in pagamentos:
        raise HTTPException(status_code=404, detail="pix nao encontrado")
    return pagamentos[pix_id]

@app.get("/saude")
def saude():
    return {"status": "ok"}
