"""SPLITLOCK live bot for predicted-crypto-race-01 (paper trading, stdlib only).

Venue facts learned live in the previous edition and baked into this design:
crypto on predicted.gg is cash-only (sell-to-open is rejected, leverage does
not exist, so effective exposure is capped by cash), accepted orders can
still be rejected asynchronously by a venue restart, and a per-order volume
cap (10% of the last minute's traded volume) refuses oversized orders.

Strategy, chosen by backtest tournaments over 120+ historical 24h race
windows (hourly BTC/ETH/SOL, 10 and 20 bps/side costs): the score is
annualized MPPM(gamma=10) over two 12-hour UTC splits and reads equity only
at split boundaries, so consistency across both splits beats one explosion.

  * Always-long equal-weight basket BTC/ETH/SOL (long-only is the best
    variant that can actually run on a cash-only venue; waiting for a
    positive momentum signal tested far worse).
  * Target exposure 1.0x equity (honest cash-only maximum) with a 2.5%
    volatility cap, then capped at 0.98x by available cash. Seven small
    tranches per symbol (~$4.7k, under the $5k volume-cap-safe size),
    6s apart, rejected tranches retried once at half size.
  * TP-lock: split return >= +0.8% -> flatten everything and stay flat
    for the rest of that split. Stop at -3% per split.
  * Flatten 20 minutes before each split boundary; re-enter split 2 with
    dynamic exposure: r1 > +0.4% -> protect 0.05x (lock the score),
    r1 < 0 -> gamble at full exposure ignoring the vol cap,
    otherwise normal vol-capped exposure.
  * Entry is only called "holding" after real positions are verified;
    holding with an empty position book and flat equity self-heals by
    re-entering. A cash_only rejection aborts entry immediately.

Every race order carries client_order_id "mf1.<commit8>.<n>" with a
persistent monotonic counter, so restarts never reuse an id. State and a
JSONL decision log survive watchdog restarts.

Environment (never commit keys):
  CT_API_KEY        predicted.gg agent API key
  RACE_COMMIT8      first 8 hex chars of the submitted commit SHA
  PREDICTED_API_URL default https://api.predicted.gg
  BOT_STATE_FILE    default ./bot_state.json
  BOT_LOG_FILE      default ./bot_log.jsonl
  BOT_DRY_RUN       "1" = compute the plan, place no orders
"""

from __future__ import annotations

import json
import math
import os
import statistics
import time
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.request import Request, urlopen

SYMBOLS = ["BTC-USD", "ETH-USD", "SOL-USD"]
SPLIT1_START = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)
SPLIT2_START = datetime(2026, 12, 23, 0, 0, tzinfo=timezone.utc)
RACE_END = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
BASE_EXPOSURE = 1.0
CASH_CAP = 0.98
PROTECT_EXPOSURE = 0.05
TP_LOCK = 0.008
SPLIT_STOP = -0.03
VOL_CAP = 0.025
TRANCHES = 7
ORDER_GAP_SEC = 6.0
POLL_SEC = 45
UA = "curl/8.0"


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def vol_capped_exposure(hourly_rets: list[float], base: float = BASE_EXPOSURE) -> float:
    """Shrink exposure when the last day was wild; never raise it."""
    if len(hourly_rets) < 8:
        return base
    vol12 = statistics.pstdev(hourly_rets) * math.sqrt(12)
    if vol12 <= VOL_CAP:
        return base
    return max(0.3, base * VOL_CAP / vol12)


def split2_exposure(r1: float, hourly_rets: list[float]) -> float:
    """Dynamic split-2 sizing from the realised split-1 return."""
    if r1 > 0.004:
        return PROTECT_EXPOSURE
    if r1 < 0:
        return BASE_EXPOSURE  # gamble: ignore the vol cap
    return vol_capped_exposure(hourly_rets)


def effective_exposure(target: float) -> float:
    """Cash-only venue: notional can never exceed available cash."""
    return min(target, CASH_CAP)


def should_lock(split_ret: float) -> str | None:
    if split_ret >= TP_LOCK:
        return "tp_lock"
    if split_ret <= SPLIT_STOP:
        return "split_stop"
    return None


def fetch_candles(symbol: str) -> list[tuple[int, float]]:
    url = f"https://api.exchange.coinbase.com/products/{symbol}/candles?granularity=3600"
    req = Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urlopen(req, timeout=20) as resp:
        rows = json.loads(resp.read().decode("utf-8"))
    return sorted((int(r[0]), float(r[4])) for r in rows)


def basket_stats(candles: dict[str, list[tuple[int, float]]]) -> tuple[float, float, list[float]]:
    mom6 = mom12 = 0.0
    for sym in SYMBOLS:
        closes = [c for _, c in candles[sym]]
        mom6 += closes[-1] / closes[-7] - 1
        mom12 += closes[-1] / closes[-13] - 1
    hourly = []
    for i in range(1, 25):
        r = sum(
            [c for _, c in candles[s]][-i] / [c for _, c in candles[s]][-i - 1] - 1
            for s in SYMBOLS
        )
        hourly.append(r / len(SYMBOLS))
    return mom6 / len(SYMBOLS), mom12 / len(SYMBOLS), hourly


class Venue:
    def __init__(self, base_url: str, api_key: str) -> None:
        self.base = base_url.rstrip("/")
        self.key = api_key

    def call(self, method: str, path: str, payload: dict | None = None) -> dict:
        last_err: Exception | None = None
        for attempt in range(5):
            data = None if payload is None else json.dumps(payload).encode("utf-8")
            req = Request(
                self.base + path, data=data, method=method,
                headers={"Authorization": f"Bearer {self.key}", "User-Agent": UA,
                         "Accept": "application/json", "Content-Type": "application/json"},
            )
            try:
                with urlopen(req, timeout=30) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except HTTPError as exc:
                body = exc.read().decode("utf-8", errors="replace")
                if exc.code < 500:
                    raise RuntimeError(f"HTTP {exc.code} {path}: {body[:300]}") from exc
                last_err = RuntimeError(f"HTTP {exc.code} {path}: {body[:200]}")
            except Exception as exc:
                last_err = exc
            time.sleep(2 * (attempt + 1))
        raise RuntimeError(f"{method} {path} failed after retries: {last_err}")

    def account(self) -> dict:
        return self.call("GET", "/v1/account")

    def positions(self) -> list[dict]:
        return self.call("GET", "/v1/positions").get("items", [])

    def order(self, client_id: str, symbol: str, side: str,
              notional: float | None = None, qty: float | None = None) -> dict:
        body: dict = {
            "client_order_id": client_id,
            "symbol": symbol,
            "asset_class": "crypto",
            "side": side,
            "type": "market",
            "time_in_force": "gtc",
        }
        if notional is not None:
            body["notional"] = f"{notional:.2f}"
        if qty is not None:
            body["qty"] = f"{qty:.8f}"
        return self.call("POST", "/v1/orders", body)


class Bot:
    def __init__(self) -> None:
        self.commit8 = os.environ["RACE_COMMIT8"].lower()
        self.venue = Venue(os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg"),
                           os.environ["CT_API_KEY"])
        self.state_path = os.environ.get("BOT_STATE_FILE", "bot_state.json")
        self.log_path = os.environ.get("BOT_LOG_FILE", "bot_log.jsonl")
        self.state = self._load_state()

    def _load_state(self) -> dict:
        if os.path.exists(self.state_path):
            with open(self.state_path, encoding="utf-8") as fh:
                return json.load(fh)
        return {"split": 1, "phase": "entering", "seq": 0,
                "split_start_equity": None, "r1": None, "exposure": None}

    def save(self) -> None:
        tmp = self.state_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.state, fh, indent=1)
        os.replace(tmp, self.state_path)

    def log(self, event: str, **fields) -> None:
        row = {"ts": now_utc().isoformat(), "event": event, **fields}
        with open(self.log_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
        print(json.dumps(row), flush=True)

    def next_id(self) -> str:
        self.state["seq"] += 1
        self.save()
        return f"mf1.{self.commit8}.{self.state['seq']}"

    def open_positions(self) -> list[dict]:
        return [p for p in self.venue.positions()
                if abs(float(p.get("qty") or 0)) > 1e-12]

    def enter(self, exposure: float, equity: float) -> bool:
        """Seven small tranches per symbol; retry a rejected tranche once at
        half size; only report success once real positions exist."""
        per_tranche = equity * exposure / (len(SYMBOLS) * TRANCHES)
        placed = 0
        for _round in range(TRANCHES):
            for sym in SYMBOLS:
                notional = per_tranche
                for attempt in range(2):
                    cid = self.next_id()
                    try:
                        res = self.venue.order(cid, sym, "buy", notional=notional)
                    except RuntimeError as exc:
                        self.log("entry_rejected", symbol=sym, attempt=attempt,
                                 notional=round(notional, 2), error=str(exc)[:200])
                        if "cash_only" in str(exc):
                            return False
                        notional /= 2
                        time.sleep(15)
                        continue
                    placed += 1
                    order = res.get("order", {})
                    fees = float(order.get("fees") or 0)
                    self.log("entry", symbol=sym, notional=round(notional, 2),
                             client_order_id=cid, status=order.get("status"),
                             filled_qty=order.get("filled_qty"),
                             fees=order.get("fees"),
                             fee_bps=round(fees / notional * 10000, 2)
                             if notional else None)
                    break
                time.sleep(ORDER_GAP_SEC)
        for wait in (15, 30, 45):
            time.sleep(wait)
            try:
                pos = self.open_positions()
            except Exception as exc:
                self.log("positions_check_error", error=str(exc)[:200])
                continue
            self.log("positions_check", open_positions=len(pos), placed=placed,
                     symbols=[p.get("symbol") for p in pos])
            if pos:
                return True
        return False

    def flatten(self, reason: str) -> None:
        for pos in self.open_positions():
            qty = float(pos.get("qty") or 0)
            side = "sell" if qty > 0 else "buy"
            cid = self.next_id()
            try:
                res = self.venue.order(cid, pos["symbol"], side, qty=abs(qty))
            except RuntimeError as exc:
                self.log("flatten_rejected", reason=reason, symbol=pos["symbol"],
                         error=str(exc)[:200])
                continue
            order = res.get("order", {})
            self.log("flatten", reason=reason, symbol=pos["symbol"], side=side,
                     qty=abs(qty), client_order_id=cid,
                     status=order.get("status"), fees=order.get("fees"))
            time.sleep(2)

    def split_bounds(self) -> tuple[datetime, datetime]:
        if self.state["split"] == 1:
            return SPLIT1_START, SPLIT2_START
        return SPLIT2_START, RACE_END

    def advance_split(self, equity: float) -> None:
        start_eq = float(self.state["split_start_equity"] or equity)
        if self.state["split"] == 1:
            self.state["r1"] = equity / start_eq - 1
            self.state["split"] = 2
            self.state["phase"] = "entering"
            self.state["split_start_equity"] = equity
            self.log("split_advance", r1=round(self.state["r1"], 5), equity=equity)
        else:
            self.state["phase"] = "done"
            self.log("done", equity=equity)
        self.save()

    def run(self) -> int:
        dry = os.environ.get("BOT_DRY_RUN") == "1"
        while True:
            now = now_utc()
            if now >= RACE_END and self.state["phase"] != "done":
                self.flatten("race_end")
                equity = float(self.venue.account()["equity"])
                self.state["phase"] = "done"
                self.save()
                self.log("done", equity=equity)
                return 0
            phase = self.state["phase"]
            if phase == "done":
                return 0
            _start, split_end = self.split_bounds()

            if phase == "entering":
                if now >= split_end:
                    equity = float(self.venue.account()["equity"])
                    if self.state["split_start_equity"] is None:
                        self.state["split_start_equity"] = equity
                    self.advance_split(equity)
                    continue
                candles = {s: fetch_candles(s) for s in SYMBOLS}
                mom6, mom12, hourly = basket_stats(candles)
                if self.state["split"] == 1:
                    target = vol_capped_exposure(hourly)
                else:
                    target = split2_exposure(float(self.state["r1"] or 0.0), hourly)
                exposure = effective_exposure(target)
                equity = float(self.venue.account()["equity"])
                self.log("plan", split=self.state["split"],
                         mom6=round(mom6, 5), mom12=round(mom12, 5),
                         target_exposure=round(target, 3),
                         exposure=round(exposure, 3), equity=equity)
                if dry:
                    return 0
                if self.state["split_start_equity"] is None:
                    # Split 1 baseline is the fresh agent's starting equity.
                    self.state["split_start_equity"] = equity
                self.state["exposure"] = exposure
                self.save()
                if self.enter(exposure, equity):
                    self.state["phase"] = "holding"
                    self.save()
                else:
                    self.log("entry_failed_all", split=self.state["split"])
                    time.sleep(60)
                continue

            if phase == "holding":
                equity = float(self.venue.account()["equity"])
                start_eq = float(self.state["split_start_equity"])
                ret = equity / start_eq - 1
                self.log("mark", split=self.state["split"], equity=equity,
                         split_ret=round(ret, 5))
                reason = should_lock(ret)
                if reason:
                    self.flatten(reason)
                    self.state["phase"] = "locked"
                    self.save()
                    continue
                if (split_end - now).total_seconds() <= 20 * 60:
                    self.flatten("pre_boundary")
                    self.state["phase"] = "locked"
                    self.save()
                    continue
                if abs(ret) < 0.0005:
                    try:
                        pos = self.open_positions()
                    except Exception:
                        pos = [1]
                    if not pos:
                        self.log("self_heal_reenter",
                                 reason="holding_but_no_position")
                        self.state["phase"] = "entering"
                        self.save()
                        continue
                time.sleep(POLL_SEC)
                continue

            # locked: flat for the rest of this split; cross the boundary
            # into the next split (or finish) once it arrives.
            if now >= split_end:
                equity = float(self.venue.account()["equity"])
                self.advance_split(equity)
                continue
            try:
                locked_equity = float(self.venue.account()["equity"])
            except Exception:
                locked_equity = None
            self.log("locked_heartbeat", split=self.state["split"],
                     equity=locked_equity,
                     seconds_to_boundary=int((split_end - now).total_seconds()))
            time.sleep(min(300.0, max(10.0, (split_end - now).total_seconds())))


if __name__ == "__main__":
    try:
        raise SystemExit(Bot().run())
    except KeyboardInterrupt:
        raise SystemExit(130)
