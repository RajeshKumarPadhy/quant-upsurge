# Quantman strategies on Zerodha Kite Connect

Five intraday option-buying strategies from Quantman's "Upsurge 25" folder, rebuilt in Python on
Kite Connect. **Paper trading is the default.** Real orders need two switches (see [Going live](#going-live)).

## Layout: strategies are separate from the engine

```
strategies/        WHAT to trade and WHEN. Pure signal logic from candles, nothing else.
  base.py          the Strategy / Leg interface the engine understands
  nf_ce_06.py ...  one file per Quantman strategy
indicators/        Supertrend, RSI, BB, ADX, CCI, Stochastic, VWAP, Keltner, pivots, CPR
engine/            HOW: Kite login, candles, option selection, paper/live orders,
                   stop-loss and trailing SL, max trades/day, square-off, daily loss cap, state, trade log
run.py             command line
tests/             offline tests with a simulated market (no Kite account needed)
```

The engine never imports a concrete strategy (a test enforces this). To add a strategy, copy one
file in `strategies/`, change it, and add the class to `strategies/__init__.py`.

## The five strategies

All are intraday, buy one option leg of the nearest ("current week") expiry, pick the strike whose
premium is closest to a target, evaluate on **completed candles**, and may re-enter on a later
candle after an exit ("Next Minute" re-entry), up to the daily trade limit.

| Name | Signal data | Candle | Leg | Exit | Window | Max/day |
|---|---|---|---|---|---|---|
| `nf_ce_06` | NIFTY spot | 3 min | Buy CE ~₹250, 8 lots | close < Supertrend(10, 2.2) | 09:15–15:25, entry before 14:00 | 10 |
| `nf_ce_12` | NIFTY spot (+ futures volume for VWAP) | 3 min | Buy CE ~₹250, 8 lots | close < Supertrend(10, 2.5) | 09:15–15:25, entry 09:20–15:00 | 3 |
| `nf_ce_01` | NIFTY near-month **futures** | 3 min | Buy CE ~₹250, 8 lots, **SL 20%** | close < Supertrend(10, 2) | 09:15–15:28, entry before 14:00 | 10 |
| `nf_pe_02` | NIFTY spot | **5 min** | Buy **PE** ~₹250, 8 lots, **SL 20%, TSL 50/50** | close > Supertrend(20, 4) | 09:15–15:25, entry before 12:00 | 5 |
| `sx_ce_01` | **SENSEX** spot | 3 min | Buy CE ~**₹500**, 8 lots | close < Supertrend(10, 2.4) | 09:15–15:28 | 10 |

Entry conditions are in each strategy file and read one-to-one against the Quantman screens.

### Interpretation choices (check these)

* **Trailing SL "X 50%, Y 50%"**: for every 50% the premium rises above entry, the stop moves up by
  50% of the entry price. With a 20% SL on a ₹250 entry: SL ₹200; at ₹375 → ₹325; at ₹500 → ₹450.
* **VWAP on NIFTY spot** (`nf_ce_12`): the index has no volume, so VWAP uses spot typical price
  weighted by the near-month future's volume.
* **CPR "narrow"** (`nf_pe_02`): previous day's |TC − BC| / pivot × 100 < 0.2.
* **Stochastic**: %K(14) unsmoothed, %D = 3-period SMA of %K (TradingView default).
* **Pivots / CPR** come from the previous session's daily candle of the signal instrument.
* **Time-of-day** conditions use the candle's close time.
* **Expiry day**: "current week" is the nearest expiry, so on expiry day it trades that day's
  contracts, as Quantman's backtest does.
* Indicator values can differ slightly from Quantman's (warm-up length, data source). Expect close but
  not identical signals. `python run.py check` prints the live values to compare against Quantman.

## Setup (Mac)

1. Python 3.11+, then:
   ```bash
   python3 -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   cp config.example.yaml config.yaml      # fill in api_key / api_secret, lots, loss cap
   ```
2. In the [Kite Connect developer console](https://developers.kite.trade/), set your app's redirect URL
   to `http://127.0.0.1:5000/`. Historical candle data must be enabled on the app.
3. Test offline: `pytest -q` (about 3–4 minutes; simulated market, no Kite calls).

## Daily routine

```bash
python run.py login     # each morning after ~07:30 IST: browser opens, log in, token is saved
python run.py check     # optional: see indicator values and which option each strategy would buy
python run.py run       # trades until 15:29, then exits. Paper mode unless --live (see below)
```

To start automatically at 09:10 IST every weekday: `scripts/install_mac_schedule.sh` (uses
`launchd` with `caffeinate` so the Mac doesn't sleep). If you haven't logged in yet, the engine
waits for a token until 10:00. On a market holiday it exits by itself.

Output: `logs/<date>.log`, `trades-paper.csv` (or `trades-live.csv`), and `state/<date>-<mode>.json`.
If the process restarts mid-day it resumes open positions and trade counts from the state file.

## Going live

Both are required, so one typo can't send real orders:

1. `mode: live` in `config.yaml`
2. `python run.py run --live` (for the scheduler, add `--live` in the plist)

Before you do:

* **Static IP.** Since 1 April 2026 Zerodha accepts API orders only from a whitelisted static IP
  (Kite developer console → Profile → IP whitelist). A home connection usually needs a static IP from
  your ISP, or run this on a cloud VM with a fixed IP.
* Orders are MARKET orders with automatic market protection (`market_protection=-1`), product MIS.
* **Stop-losses are managed by this program**, not placed as exchange SL orders. If the Mac sleeps,
  loses network or the process dies, positions are unprotected. Zerodha also auto-squares-off MIS
  positions near 15:25.
* If an entry or exit order fails in live mode, that strategy halts for the day and logs an error
  saying to close the position manually.
* Lots are per strategy in `config.yaml`. 8 lots = 520 NIFTY / 160 SENSEX quantity per trade, and
  all five can be in a trade at once.
* Run it in paper mode for a few weeks and compare `trades-paper.csv` with Quantman's results first.
