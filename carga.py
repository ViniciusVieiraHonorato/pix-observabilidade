import os
import random
import time
from collections import Counter

import httpx

API_URL = os.getenv("PIX_API_URL", "http://localhost:8000")
DURACAO = int(os.getenv("LOAD_DURATION_SECONDS", "0"))
INTERVALO_MIN = float(os.getenv("LOAD_INTERVAL_MIN", "0.1"))
INTERVALO_MAX = float(os.getenv("LOAD_INTERVAL_MAX", "0.5"))

contagem: Counter[str] = Counter()
inicio = time.monotonic()

try:
    while DURACAO == 0 or time.monotonic() - inicio < DURACAO:
        try:
            resposta = httpx.post(
                f"{API_URL}/pix",
                json={
                    "chave": "usuario-estudo@example.com",
                    "valor": round(random.uniform(1, 500), 2),
                },
                timeout=5,
            )
            contagem[str(resposta.status_code)] += 1
            print(resposta.status_code, flush=True)
        except httpx.HTTPError as erro:
            contagem["erro_conexao"] += 1
            print("erro", erro, flush=True)
        time.sleep(random.uniform(INTERVALO_MIN, INTERVALO_MAX))
except KeyboardInterrupt:
    pass
finally:
    total = sum(contagem.values())
    print(f"\nResumo ({total} requisicoes): {dict(contagem)}")
