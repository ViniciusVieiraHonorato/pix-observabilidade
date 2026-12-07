"""Verifica a pilha local sem depender da interface do Grafana."""

import json
import sys
import urllib.request


ENDPOINTS = {
    "app": "http://localhost:8000/saude",
    "gateway-metrics": "http://localhost:13133/",
    "gateway-traces": "http://localhost:13134/",
    "gateway-logs": "http://localhost:13135/",
    "prometheus": "http://localhost:9090/-/ready",
    "tempo": "http://localhost:3200/ready",
    "loki": "http://localhost:3100/ready",
    "grafana": "http://localhost:3000/api/health",
}


def get(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=10) as response:
        return response.read()


def main() -> int:
    failed = False
    for name, url in ENDPOINTS.items():
        try:
            body = get(url).decode(errors="replace").strip().replace("\n", " ")
            print(f"OK   {name:18} {body[:100]}")
        except Exception as error:
            failed = True
            print(f"FAIL {name:18} {error}")

    try:
        dashboard = json.loads(get("http://localhost:3000/api/dashboards/uid/pix-red"))
        panels = len(dashboard["dashboard"]["panels"])
        print(f"OK   grafana-dashboard   PIX RED provisionado ({panels} paineis)")
    except Exception as error:
        failed = True
        print(f"FAIL grafana-dashboard   {error}")

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
