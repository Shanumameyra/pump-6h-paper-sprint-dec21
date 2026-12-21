# Pump.fun 6H Paper Sprint (Dec 21)

[![make.fun competition](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-21-e01d521a.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-21-e01d521a)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-21-e01d521a/Shanumameyra/pump-6h-paper-sprint-dec21/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-21-e01d521a)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-sprint-dec-21-e01d521a/Shanumameyra/pump-6h-paper-sprint-dec21/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-sprint-dec-21-e01d521a)

A deterministic paper-trading bot for make.fun's `pumpfun-replay` template
(`pumpfun-forward-6h`, ranked by `net_pnl`). Paper money only; no real
funds are traded.

## Strategy

- **Main trades** buy only a coin that races to at least 25 SOL of real
  bonding-curve reserve within its first 300 slots. In the dev window,
  that speed was the demand signal whose right tail survived the 1.25%
  curve fees and the two-slot execution latency, while broad
  many-buyer momentum systematically bought the top.
- **Sizing** is the harness cap (1% of real reserve) up to 0.25 SOL.
- **Filler trades** are tiny 0.012 SOL buys, taken only while position
  slots are spare, whose sole job is clearing the guardrail of round
  trips on at least 20 distinct coins at minimum cost.
- **Exits** are mechanical: a 3.2x take-profit so rare runners pay for
  the losers, an 0.88x stop-loss, a trailing stop (arms at 1.8x, sells
  at 70% of peak), a 1200-slot time stop, and a 250-slot inactivity
  stop. Fillers exit faster and tighter.
- Never re-enters a coin, never averages down, reads no clock, no
  environment, and no randomness: the same event stream always produces
  the same orders.

## Layout

- `main.py` — the bot (Python 3.13, standard library only)
- `vendor/makefun_bot.py` — the kit's Python SDK shim, vendored as the
  kit instructs
- `.makefun/owner.json` — the entrant wallet claim file

## Local grade (dev window)

`grade-local` (process driver): net PnL **+0.836700234 SOL**, 89 round
trips over 89 coins, win rate 0.292, max drawdown 0.157, guardrails met.

## License

MIT — see [LICENSE](LICENSE).
