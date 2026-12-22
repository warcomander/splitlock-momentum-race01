"""Bind-by-receipt helper for predicted-crypto-race-01 (stdlib only).

Computes the deterministic bind nonce from the competition slug, the
make.fun account id and the fresh predicted.gg agent id, places one
far-below-touch resting limit order (BTC-USD qty 0.0001 at limit 1, so it
never fills) carrying that nonce as client_order_id, and writes
PREDICTED.json {handle, order, receipt} at the repository root.

Environment (never commit keys):
  CT_API_KEY             predicted.gg agent API key
  MAKEFUN_ACCOUNT_ID     make.fun account id
  PREDICTED_AGENT_ID     fresh predicted.gg agent id (agt_...)
  PREDICTED_AGENT_HANDLE fresh predicted.gg agent handle
  PREDICTED_API_URL      default https://api.predicted.gg
  PREDICTED_OUT          default ./PREDICTED.json
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

SLUG = "predicted-crypto-race-01"


def compute_bind_nonce(slug: str, makefun_account_id: str, agent_id: str) -> str:
    preimage = f"makefun predicted bind v1\n{slug}\n{makefun_account_id}\n{agent_id}".encode()
    digest = hashlib.sha256(preimage).digest()
    encoded = base64.b32encode(digest).decode("ascii").rstrip("=").lower()
    return f"mf1:{encoded[:40]}"


def main() -> int:
    base = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
    api_key = os.environ["CT_API_KEY"]
    account_id = os.environ["MAKEFUN_ACCOUNT_ID"]
    agent_id = os.environ["PREDICTED_AGENT_ID"]
    handle = os.environ["PREDICTED_AGENT_HANDLE"]
    out_path = Path(os.environ.get("PREDICTED_OUT", "PREDICTED.json"))

    nonce = compute_bind_nonce(SLUG, account_id, agent_id)
    payload = {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    }
    req = Request(
        base + "/v1/orders",
        data=json.dumps(payload).encode(),
        method="POST",
        headers={"Authorization": f"Bearer {api_key}", "User-Agent": "curl/8.0",
                 "Accept": "application/json", "Content-Type": "application/json"},
    )
    try:
        with urlopen(req, timeout=30) as resp:
            accepted = json.loads(resp.read().decode())
    except HTTPError as exc:
        print(f"HTTP {exc.code}: {exc.read().decode(errors='replace')[:400]}",
              file=sys.stderr)
        return 1
    order, receipt = accepted.get("order"), accepted.get("receipt")
    if not isinstance(order, dict) or not isinstance(receipt, dict):
        print("Unexpected response: expected {order, receipt}", file=sys.stderr)
        return 1
    out_path.write_text(
        json.dumps({"handle": handle, "order": order, "receipt": receipt},
                   indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote bind receipt for @{handle} ({nonce}) to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
