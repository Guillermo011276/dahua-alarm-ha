#!/usr/bin/env python3
"""Prueba standalone de la API Open IoT de DoLynk, sin Home Assistant.

Uso:
  python3 test_api.py --region frankfurt --product-id ID --access-key AK
  python3 test_api.py ... --body '{"deviceId": "..."}'   # además llama getAccessoryStatus

La clave secreta (SecretAccessKey) se toma de la variable DOLYNK_SECRET_KEY
o se pide por consola sin mostrarse. Nunca se imprime el token ni la clave.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid

REGIONS = {
    "frankfurt": "https://open-api-fk.dolynkcloud.com",
    "oregon": "https://open-api-or.dolynkcloud.com",
    "singapore": "https://open-api-sg.dolynkcloud.com",
}
PATH_TOKEN = "/open-api/api-base/auth/getAppAccessToken"
PATH_ACCESSORY_STATUS = "/open-api/api-iot/device/alarm/getAccessoryStatus"


def sign(secret: str, factor: str) -> str:
    return hmac.new(secret.encode(), factor.encode(), hashlib.sha512).hexdigest().upper()


def headers(ak: str, product_id: str, secret: str, token: str | None) -> dict[str, str]:
    ts = int(time.time() * 1000)
    nonce = str(uuid.uuid4())
    factor = f"{ak}{ts}{nonce}" if token is None else f"{ak}{token}{ts}{nonce}"
    h = {
        "Content-Type": "application/json",
        "Accept-Language": "en-US",
        "Version": "V1",
        "AccessKey": ak,
        "ProductId": str(product_id),
        "Timestamp": str(ts),
        "Nonce": nonce,
        "Sign": sign(secret, factor),
        "X-TraceId-Header": str(uuid.uuid4()),
    }
    if token is not None:
        h["AppAccessToken"] = token
        h["Sign-Type"] = "simple"
    return h


def post(base: str, path: str, h: dict[str, str], body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, headers=h, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode()
    except urllib.error.HTTPError as err:
        raw = err.read().decode()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"success": False, "msg": f"respuesta no JSON: {raw[:200]}"}


def main() -> int:
    p = argparse.ArgumentParser(description="Prueba la API de DoLynk")
    p.add_argument("--region", choices=REGIONS, default="frankfurt")
    p.add_argument("--product-id", required=True)
    p.add_argument("--access-key", required=True)
    p.add_argument("--body", help="JSON para getAccessoryStatus (opcional)")
    args = p.parse_args()

    secret = os.environ.get("DOLYNK_SECRET_KEY") or getpass.getpass("SecretAccessKey: ")
    base = REGIONS[args.region]

    token_resp = post(base, PATH_TOKEN, headers(args.access_key, args.product_id, secret, None))
    if token_resp.get("success") is not True:
        print(f"Token: FALLÓ -> code={token_resp.get('code')} msg={token_resp.get('msg')}")
        return 1
    token = token_resp["data"]["appAccessToken"]
    print("Token: OK (no se muestra)")

    if args.body is None:
        return 0

    try:
        body = json.loads(args.body)
    except json.JSONDecodeError as err:
        print(f"--body no es JSON válido: {err}")
        return 2

    status = post(
        base,
        PATH_ACCESSORY_STATUS,
        headers(args.access_key, args.product_id, secret, token),
        body,
    )
    print(json.dumps(status, indent=2, ensure_ascii=False))
    return 0 if status.get("success") is True else 1


if __name__ == "__main__":
    sys.exit(main())
