import random
import time

import httpx

while True:
    try:
        r = httpx.post(
            "http://localhost:8000/pix",
            json={"chave": "vitor@email.com", "valor": round(random.uniform(1, 500), 2)},
            timeout=5,
        )
        print(r.status_code)
    except Exception as e:
        print("erro", e)
    time.sleep(random.uniform(0.1, 0.5))

