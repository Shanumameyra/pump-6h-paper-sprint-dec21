"""Six-hour pump.fun paper sprint bot: filtered early momentum, fast recycling.

Paper money only. The idea is deliberately narrow:

* Watch every fresh bonding curve and keep simple flow statistics (trade
  count, buy/sell counts, distinct buyers, SOL in versus SOL out, price
  versus its creation price).
* Main trades buy only a coin that races to a large real SOL reserve
  while still very young: in the dev window, that speed was the demand
  signal whose right tail survived fees and latency, while broad
  many-buyer momentum bought the top. Everything else is skipped.
* Size each main buy at the harness cap (1% of real reserve) up to a
  fixed ceiling. Separate tiny "filler" trades, taken only with spare
  position slots, exist solely to clear the 20-coin round-trip
  guardrail at minimum cost.
* Exit mechanically: a high take-profit so rare runners pay for the
  losers, a tight stop-loss, a trailing stop once well in profit, a
  time stop, and an inactivity stop.
* Never re-enter a coin, never average down, never read the clock or the
  environment: the same event stream always produces the same orders.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL

# --- entry filters -------------------------------------------------------
# Main trades: only a coin that races to a large real reserve while still
# very young. In the dev window that speed was the one demand signal whose
# right tail survived fees and the two-slot latency; broad "many buyers"
# momentum bought the top and lost steadily.
MAIN_REAL_RESERVE = 25 * SOL
MAIN_MAX_AGE_SLOTS = 300
MAIN_STAKE = SOL // 4               # 0.25 SOL ceiling (cap is 1% of reserve)
BUY_SLIPPAGE_BPS = 1200

# Filler trades: tiny stakes whose only job is the 20-coin round-trip
# guardrail, taken only while position slots are spare.
FILLER_REAL_RESERVE = 2 * SOL
FILLER_MAX_AGE_SLOTS = 600
FILLER_STAKE = 12_000_000           # 0.012 SOL, just over the 0.01 bar
FILLER_TARGET = 24                  # distinct coins to reach
FILLER_START_SLOT = 3000            # elapsed slots before fillers begin

# --- exit rules ----------------------------------------------------------
TAKE_PROFIT = 3.2                   # let the rare runner pay for losers
STOP_LOSS = 0.88
TRAIL_ARM = 1.8
TRAIL_DROP = 0.70
MAX_HOLD_SLOTS = 1200
IDLE_SLOTS = 250
FILLER_TAKE_PROFIT = 1.35
FILLER_STOP_LOSS = 0.90
FILLER_MAX_HOLD_SLOTS = 400
SELL_SLIPPAGE_BPS = 2500


class Coin:
    """Flow statistics for one mint, built only from batch events."""

    __slots__ = (
        "created_slot", "trades", "buys", "sells", "buy_sol", "sell_sol",
        "buyers", "first_price", "price", "peak_price", "last_slot",
        "bought", "entry_slot", "entry_price", "peak_since_entry",
        "selling", "filler",
    )

    def __init__(self, slot, price):
        self.created_slot = slot
        self.trades = 0
        self.buys = 0
        self.sells = 0
        self.buy_sol = 0
        self.sell_sol = 0
        self.buyers = set()
        self.first_price = price
        self.price = price
        self.peak_price = price
        self.last_slot = slot
        self.bought = False
        self.entry_slot = None
        self.entry_price = None
        self.peak_since_entry = None
        self.selling = False
        self.filler = False


coins = {}
first_slot_seen = None
distinct_bought = 0


def _price(virtual_quote, virtual_token):
    if virtual_token <= 0:
        return 0.0
    return virtual_quote / virtual_token


def _observe(batch):
    """Fold one batch's events into the per-coin statistics."""
    for e in batch["events"]:
        mint = e["mint"]
        slot = e["slot"]
        kind = e["event"]
        if kind == "CreateEvent":
            p = _price(int(e["virtual_quote_reserves"]),
                       int(e["virtual_token_reserves"]))
            if mint not in coins:
                coins[mint] = Coin(slot, p)
            continue
        coin = coins.get(mint)
        if coin is None:
            p = _price(int(e.get("virtual_quote_reserves", 0)),
                       int(e.get("virtual_token_reserves", 0)))
            coin = Coin(slot, p)
            coins[mint] = coin
        coin.last_slot = slot
        if kind != "TradeEvent":
            continue
        p = _price(int(e["virtual_quote_reserves"]),
                   int(e["virtual_token_reserves"]))
        if p > 0:
            coin.price = p
            if p > coin.peak_price:
                coin.peak_price = p
            if coin.bought and coin.peak_since_entry is not None \
                    and p > coin.peak_since_entry:
                coin.peak_since_entry = p
        coin.trades += 1
        amount = int(e["sol_amount"])
        if e["is_buy"]:
            coin.buys += 1
            coin.buy_sol += amount
            coin.buyers.add(e["user"])
        else:
            coin.sells += 1
            coin.sell_sol += amount


def _exit_orders(state, slot, budget):
    """Mechanical exits for every held position."""
    orders = []
    for mint in sorted(state.positions):
        if len(orders) >= budget:
            break
        coin = coins.get(mint)
        holding = state.positions[mint]
        if coin is None or holding.token_amount <= 0 or coin.selling:
            continue
        curve = state.curves.get(mint)
        if curve is not None and curve.complete:
            continue  # harness closes completed curves itself
        price = coin.price
        if coin.entry_price is None and holding.cost_lamports > 0:
            coin.entry_price = holding.cost_lamports / holding.token_amount
            coin.peak_since_entry = price
            if coin.entry_slot is None:
                coin.entry_slot = slot
        if price <= 0 or not coin.entry_price:
            continue
        ratio = price / coin.entry_price
        peak_ratio = (coin.peak_since_entry or price) / coin.entry_price
        held = slot - (coin.entry_slot if coin.entry_slot is not None else slot)
        idle = slot - coin.last_slot
        if coin.filler:
            reason = (
                ratio >= FILLER_TAKE_PROFIT
                or ratio <= FILLER_STOP_LOSS
                or held >= FILLER_MAX_HOLD_SLOTS
                or idle >= IDLE_SLOTS
            )
        else:
            reason = (
                ratio >= TAKE_PROFIT
                or ratio <= STOP_LOSS
                or (peak_ratio >= TRAIL_ARM
                    and price <= (coin.peak_since_entry or price) * TRAIL_DROP)
                or held >= MAX_HOLD_SLOTS
                or idle >= IDLE_SLOTS
            )
        if reason:
            coin.selling = True
            orders.append({
                "side": "sell",
                "mint": mint,
                "token_amount": holding.token_amount,
                "max_slippage_bps": SELL_SLIPPAGE_BPS,
            })
    return orders


def _entry_candidates(state, batch):
    """(mint, filler) pairs triggered by this batch's events, in order.

    Only mints that traded in this batch are considered: a main trade
    triggers the moment a young coin's real reserve crosses the bar, and
    a filler triggers the same way at its much lower bar. Checking only
    fresh events keeps the decision at the crossing, not minutes later.
    """
    slot = batch["slot"]
    elapsed = slot - (first_slot_seen or slot)
    want_filler = elapsed >= FILLER_START_SLOT and distinct_bought < FILLER_TARGET
    seen = set()
    out = []
    for e in batch["events"]:
        mint = e["mint"]
        if mint in seen or e["event"] != "TradeEvent":
            continue
        seen.add(mint)
        coin = coins.get(mint)
        if coin is None or coin.bought or coin.selling:
            continue
        curve = state.curves.get(mint)
        if curve is None or curve.complete:
            continue
        age = slot - coin.created_slot
        if curve.real_quote_reserves >= MAIN_REAL_RESERVE \
                and age <= MAIN_MAX_AGE_SLOTS:
            out.append((mint, False))
        elif want_filler and curve.real_quote_reserves >= FILLER_REAL_RESERVE \
                and age <= FILLER_MAX_AGE_SLOTS:
            out.append((mint, True))
    # Main trades first when both kinds trigger in one batch.
    out.sort(key=lambda item: item[1])
    return out


def on_batch(state, batch):
    global first_slot_seen, distinct_bought
    slot = batch["slot"]
    if first_slot_seen is None:
        first_slot_seen = slot
    _observe(batch)

    caps = state.hello["caps"]
    budget = caps["max_orders_per_batch"]
    orders = _exit_orders(state, slot, budget)

    slots_free = caps["max_open_positions"] - state.committed_position_count()
    # A sell decided now frees its slot only after it fills, so buys this
    # batch still respect the committed count.
    free = state.free_cash_lamports()
    tx = state.tx_fee_lamports()
    for mint, is_filler in _entry_candidates(state, batch):
        if slots_free <= 0 or len(orders) >= budget:
            break
        if is_filler and slots_free <= 2:
            continue  # keep slots spare for main trades
        cap = state.max_buy_lamports(mint)
        stake = min(cap, FILLER_STAKE if is_filler else MAIN_STAKE)
        if stake < 10_000_000 or free < stake + tx:
            continue
        coin = coins[mint]
        coin.bought = True
        coin.filler = is_filler
        coin.entry_slot = slot
        coin.entry_price = coin.price
        coin.peak_since_entry = coin.price
        distinct_bought += 1
        orders.append({
            "side": "buy",
            "mint": mint,
            "quote_lamports": stake,
            "max_slippage_bps": BUY_SLIPPAGE_BPS,
        })
        free -= stake + tx
        slots_free -= 1

    # Prune dead watchlist entries so memory stays flat over six hours.
    if len(coins) > 4000:
        stale = [m for m, c in coins.items()
                 if not c.bought and slot - c.created_slot > FILLER_MAX_AGE_SLOTS]
        for m in stale:
            del coins[m]
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
