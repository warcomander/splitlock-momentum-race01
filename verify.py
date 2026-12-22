"""Offline verification for the SPLITLOCK race-01 entry (stdlib only).

Checks the pure decision core (vol cap, cash cap, split-2 dynamics,
TP-lock/stop), the bind nonce shape, the PREDICTED.json bind file shape
and size, and reproduces the grader sandbox: main.py run twice must
produce byte-identical /output/PREDICTED.json.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import bot  # noqa: E402
from bind import compute_bind_nonce  # noqa: E402


def check(name: str, cond: bool) -> None:
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        raise SystemExit(f"verification failed: {name}")


def main() -> int:
    # Decision core
    calm = [0.001, -0.001] * 12
    wild = [0.02, -0.02] * 12
    check("volcap calm keeps 1.0", bot.vol_capped_exposure(calm) == 1.0)
    check("volcap wild shrinks", 0.3 <= bot.vol_capped_exposure(wild) < 1.0)
    check("cash cap 0.98", bot.effective_exposure(1.0) == 0.98)
    check("cash cap passthrough", bot.effective_exposure(0.05) == 0.05)
    check("split2 protect", bot.split2_exposure(0.005, calm) == 0.05)
    check("split2 gamble ignores volcap", bot.split2_exposure(-0.01, wild) == 1.0)
    check("split2 normal volcapped", bot.split2_exposure(0.002, wild) < 1.0)
    check("tp lock at +0.8%", bot.should_lock(0.008) == "tp_lock")
    check("no lock at +0.79%", bot.should_lock(0.0079) is None)
    check("stop at -3%", bot.should_lock(-0.03) == "split_stop")
    check("tranches give >=12 fills", bot.TRANCHES * len(bot.SYMBOLS) >= 12)
    check("tranche <= $5k at full exposure",
          100000 * bot.effective_exposure(1.0) / (bot.TRANCHES * len(bot.SYMBOLS)) <= 5000)
    check("exposure never above 1.0", bot.BASE_EXPOSURE <= 1.0)

    # Bind nonce: deterministic, exact shape
    n1 = compute_bind_nonce("predicted-crypto-race-01", "acct", "agt_x")
    n2 = compute_bind_nonce("predicted-crypto-race-01", "acct", "agt_x")
    check("nonce deterministic", n1 == n2)
    check("nonce shape", re.fullmatch(r"mf1:[a-z2-7]{40}", n1) is not None)
    check("tag shape", re.fullmatch(r"mf1\.[0-9a-f]{8}\.\d+", "mf1.0123abcd.7") is not None)

    # PREDICTED.json bind file
    raw = (HERE / "PREDICTED.json").read_bytes()
    check("PREDICTED.json < 16384 bytes", len(raw) < 16384)
    data = json.loads(raw)
    check("handle present", bool(data.get("handle")))
    check("order nonce shape",
          re.fullmatch(r"mf1:[a-z2-7]{40}",
                       data["order"]["client_order_id"]) is not None)
    check("receipt signature present", bool(data["receipt"].get("signature")))

    # Grader reproduction: main.py twice, byte-identical output
    outputs = []
    for _ in range(2):
        with tempfile.TemporaryDirectory() as tmp:
            env = {**os.environ, "MAKEFUN_BOT_DIR": str(HERE),
                   "MAKEFUN_OUTPUT_DIR": tmp}
            subprocess.run([sys.executable, str(HERE / "main.py")],
                           env=env, check=True)
            outputs.append((Path(tmp) / "PREDICTED.json").read_bytes())
    check("main.py 2x byte-identical", outputs[0] == outputs[1] == raw)
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
