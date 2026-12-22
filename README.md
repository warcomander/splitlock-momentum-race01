# splitlock-momentum-race01

[![make.fun · predicted-crypto-race-01](https://make.fun/badge/predicted-crypto-race-01.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![rank](https://make.fun/badge/predicted-crypto-race-01/warcomander/splitlock-momentum-race01/rank.svg)](https://make.fun/bounty/predicted-crypto-race-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)
[![reward](https://make.fun/badge/predicted-crypto-race-01/warcomander/splitlock-momentum-race01/reward.svg)](https://make.fun/bounty/predicted-crypto-race-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-race-01)

SPLITLOCK: a live crypto paper-trading bot for predicted.gg, built for the
24-hour race window (2026-12-22 12:00Z to 2026-12-23 12:00Z) scored by
annualized MPPM (gamma = 10) over two 12-hour UTC splits. MPPM reads equity
only at split boundaries and punishes a negative split hard, so the whole
design is about banking a consistent gain in each split separately.

## Strategy

Chosen by backtest tournaments over 120+ historical 24-hour race windows
(hourly BTC/ETH/SOL from Coinbase, 10 and 20 bps/side costs, both sample
halves), against starter momentum, static, directional and trailing-lock
variants. Venue facts from live trading in the previous edition shape the
execution layer: crypto is cash-only (no shorts, no leverage), accepted
orders can still be rejected by a venue restart, and orders are capped at
10% of the last minute's traded volume.

- Always-long equal-weight basket BTC/ETH/SOL. On a cash-only venue this
  long-only variant beat every signal-gated variant; waiting for positive
  momentum tested far worse.
- Target exposure 1.0x equity (the honest cash-only maximum; there is no
  leverage to ask for) with a 2.5% volatility cap, then capped at 0.98x by
  available cash. Seven small tranches per symbol (~$4.7k each, under the
  volume-cap-safe size), 6 seconds apart, rejected tranches retried once
  at half size (21 entry fills per split,
  clearing the 10-fill gate with room to spare).
- TP-lock at +0.8% split equity: flatten everything and stay flat for the
  rest of that split. Stop at -3% per split. Forced flatten 20 minutes
  before each split boundary.
- Dynamic split-2 sizing: split-1 return above +0.4% protects the score at
  0.05x exposure; a negative split 1 gambles at full exposure ignoring the
  vol cap; anything in between runs the normal vol-capped exposure.
- Entry only counts as holding after real positions are verified on the
  venue; holding with an empty position book self-heals by re-entering.
  Every race order is tagged `mf1.<commit8>.<n>` with a persistent
  monotonic counter, and state survives watchdog restarts.

Tournament headline (median MPPM, P(MPPM > 0), 10 bps/side): SPLITLOCK
long-only at full cash exposure with TP-lock +0.8% and stop -3% scored +1.27 / 0.59
(+0.95 / 0.55 at 20 bps/side), versus the starter-like momentum bot at
about 0.00 / 0.24.

## Run

```sh
# bind once (writes PREDICTED.json)
CT_API_KEY=... MAKEFUN_ACCOUNT_ID=... PREDICTED_AGENT_ID=... \
  PREDICTED_AGENT_HANDLE=... python3 bind.py
# offline verification (decision core, bind shape, grader reproduction)
python3 verify.py
# live bot (watchdog restarts it; state survives restarts)
CT_API_KEY=... RACE_COMMIT8=<commit8> python3 bot.py
# sandbox entrypoint (copies PREDICTED.json to /output)
python3 main.py
```

Paper trading only; no real money moves. API keys stay in the local
environment and are never committed.
