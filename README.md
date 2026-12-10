# meteora-pool-scout

A small command-line scout for **Meteora DLMM** pools on Solana: it finds pools where
liquidity providers are earning the most fees relative to TVL right now, ranks them
with a single score that also looks at volume momentum and token market data,
filters out tokens that look like rugs, and can ping you on Telegram when a pool
heats up. A Bid-Ask calculator tells you how many bins a range needs.

It is **read-only analytics**. No wallet, no private keys, no transactions: it only
reads public APIs and prints what it finds. Entering and exiting positions stays manual.

No third-party dependencies, only the Python standard library (3.11+).

## Install

```bash
git clone https://github.com/kulikovae/meteora-pool-scout
cd meteora-pool-scout
pip install -e .        # or run without installing: python -m pool_scout ...
```

## Usage

```bash
# Top SOL pools by combined score
pool-scout scan

# Pools that are hot right now: last hour's fee yield extrapolated to a day
pool-scout scan --sort pace --min-tvl 20000 --min-volume 200000

# Skip tiny and brand-new tokens
pool-scout scan --min-mcap 1000000 --min-age 24

# Only some bin steps, as JSON
pool-scout scan --bin-step 80 --bin-step 100 --json

# See which pools were dropped as rug risks, and why
pool-scout scan --show-excluded
```

Example output (numbers from the test fixtures, not live data):

```
#  Pair       Score  Step    Fee      TVL  Vol 24h  Fee/TVL 24h  Pace/day   Mom   MCap   1h   Age  Rug  Flags
-  ---------  -----  ----  -----  -------  -------  -----------  --------  ----  -----  ---  ----  ---  --------------
1  BONKX-SOL     45   100  1.00%  $120.0K    $2.4M        20.0%     36.0%  1.8x  $2.1M  +4%    5d    9  rug: 2 warn
2  WIF-SOL        7    80  0.30%  $900.0K    $3.0M         1.0%      0.8%  0.8x  $1.9B  +0%  400d    -  rug: unchecked

#1 https://app.meteora.ag/dlmm/PoolBonkx11111111111111111111111111111111111
#2 https://app.meteora.ag/dlmm/PoolWif111111111111111111111111111111111111
Excluded 1 pool(s) as rug risks:
  NEWCOIN-SOL      freeze authority enabled; danger: Freeze Authority still enabled; rugcheck score 78 > 50
```

### Metrics

| Column | Meaning |
|---|---|
| Fee/TVL 24h | fees earned by the pool in 24h divided by its TVL |
| Pace/day | the last hour's fees/TVL multiplied by 24: shows pools that are heating up |
| Mom | volume momentum: last hour's volume x 24 divided by 24h volume (above 1 = accelerating) |
| MCap, 1h, Age | token market cap, 1h price change and age of its oldest pair (Dexscreener) |
| Rug | RugCheck risk score of the token (higher = riskier) |
| Score | 0-100, see below |

### Score

Each component is capped to 0..1 so a single outlier cannot dominate, then they are
averaged with weights you can change in the `[score]` section of the config:

| Component | Weight | Full marks at |
|---|---|---|
| fee pace (last hour x 24) | 0.40 | 100 % / day |
| fee/TVL 24h | 0.25 | 50 % |
| volume momentum | 0.20 | 2x the 24h average |
| turnover (24h volume / TVL) | 0.15 | 20x |

A token whose price fell 25 % or more in the last hour gets a `dump` flag and its
score is multiplied by 0.8. Flags `pump` (+50 % in 1h) and `new` (younger than 24h)
are informational.

### Rug filter

Fee yield is worthless if the token goes to zero, so after scoring the best pools
(`check_top`, 40 by default) are checked against [RugCheck](https://rugcheck.xyz) and
Meteora's token metadata. A pool is **dropped** when:

- the token's freeze authority is still enabled (it can freeze your tokens),
- RugCheck reports any `danger`-level risk (mint authority, freeze authority, etc.),
- the RugCheck risk score is above `max_score` (50).

Each `warn`-level risk (top holders own most of the supply, few LP providers, ...)
cuts the score by 10 %, down to half at most. Tokens RugCheck has no report for are
kept with a `rug: unchecked` flag. Every rule is configurable in `[risk]`; `--no-risk`
turns the filter off.

## Bid-Ask calculator

How many bins does a single-sided SOL Bid-Ask position need to cover a -50 / -60 / -70 %
drop, and what is the average buy price if the whole range fills?

```bash
pool-scout bins --bin-step 100
pool-scout bins --pool <POOL_ADDRESS> --drop 60 --amount 5   # bin step and price from Meteora
```

```
Bid-Ask: bin step 100 (1.00% per bin), single-sided below the price

Drop  Bins  Lowest bin  Avg fill  Deeper half
----  ----  ----------  --------  -----------
-50%    70      -50.2%    -38.2%          75%
-60%    93      -60.4%    -47.4%          75%
-70%   121      -70.0%    -57.0%          75%
```

Each DLMM bin is `1 + bin_step / 10000` times the previous one, so covering a drop `d`
takes `ceil(ln(1 / (1 - d)) / ln(1 + bin_step / 10000))` bins. The Bid-Ask shape is
approximated as linear (the k-th bin below the price gets weight k).

## Telegram alerts

`watch` re-runs the scan every few minutes and sends an alert when a pool passes all
three thresholds in `[watch]`: score >= 40, fee pace >= 20 %/day and volume momentum
>= 1.5x. The same pool is not alerted again within the cooldown (6h).

```bash
export TELEGRAM_BOT_TOKEN=123456:ABC...   # create a bot with @BotFather
export TELEGRAM_CHAT_ID=123456789         # your chat id (e.g. from @userinfobot)

pool-scout watch                  # every 10 minutes until Ctrl+C
pool-scout watch --once           # a single round, handy for cron
pool-scout watch --once --dry-run # print alerts instead of sending them
```

An alert looks like this:

```
🔥 BONKX-SOL · score 45
Fee pace 36.0%/day · 24h 20.0% · volume 1.8x
TVL $120.0K · MCap $2.1M · 1h +4% · age 5d
Bin step 100 · Bid-Ask bins: -50% → 70 · -60% → 93 · -70% → 121
Flags: rug: 2 warn
https://app.meteora.ag/dlmm/PoolBonkx11111111111111111111111111111111111
```

The bot token only ever lives in the environment; it is never written to the config,
the state file or error messages.

## Configuration

Copy `pool-scout.example.toml` to `pool-scout.toml` (git-ignored) and adjust the
defaults. Command-line flags override the file.

## Data sources

- [Meteora DLMM API](https://docs.meteora.ag/developer-guides/dlmm/api-reference/overview):
  `GET https://dlmm.datapi.meteora.ag/pools`
- [Dexscreener API](https://docs.dexscreener.com/api/reference):
  `GET https://api.dexscreener.com/tokens/v1/solana/{addresses}` (up to 30 tokens per call)
- [RugCheck API](https://api.rugcheck.xyz/swagger/index.html):
  `GET https://api.rugcheck.xyz/v1/tokens/{mint}/report/summary`
- [Telegram Bot API](https://core.telegram.org/bots/api#sendmessage): `sendMessage`

## Development

```bash
python -m unittest discover -s tests -v
```

Tests run against recorded fixtures and never touch the network.

## Disclaimer

Not financial advice. High fee yield usually means high volatility; memecoin pools
can lose most of their value in minutes.
