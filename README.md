# meteora-pool-scout

A small command-line scout for **Meteora DLMM** pools on Solana: it finds pools where
liquidity providers are earning the most fees relative to TVL right now, and ranks them
with a single score that also looks at volume momentum and token market data.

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
```

Example output (numbers from the test fixtures, not live data):

```
#  Pair         Score  Step    Fee      TVL  Vol 24h  Fee/TVL 24h  Pace/day   Mom     MCap    1h    Age  Flags
-  -----------  -----  ----  -----  -------  -------  -----------  --------  ----  -------  ----  -----  ---------
1  NEWCOIN-SOL     76   125  2.00%   $15.0K  $400.0K        40.0%    144.0%  3.6x  $410.0K  -35%     2h  dump -35%, new
2  BONKX-SOL       57   100  1.00%  $120.0K    $2.4M        20.0%     36.0%  1.8x    $2.1M   +4%     5d

#1 https://app.meteora.ag/dlmm/PoolNewcoin111111111111111111111111111111111
#2 https://app.meteora.ag/dlmm/PoolBonkx11111111111111111111111111111111111
```

### Metrics

| Column | Meaning |
|---|---|
| Fee/TVL 24h | fees earned by the pool in 24h divided by its TVL |
| Pace/day | the last hour's fees/TVL multiplied by 24: shows pools that are heating up |
| Mom | volume momentum: last hour's volume x 24 divided by 24h volume (above 1 = accelerating) |
| MCap, 1h, Age | token market cap, 1h price change and age of its oldest pair (Dexscreener) |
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

## Configuration

Copy `pool-scout.example.toml` to `pool-scout.toml` (git-ignored) and adjust the
defaults. Command-line flags override the file.

## Data sources

- [Meteora DLMM API](https://docs.meteora.ag/developer-guides/dlmm/api-reference/overview):
  `GET https://dlmm.datapi.meteora.ag/pools`
- [Dexscreener API](https://docs.dexscreener.com/api/reference):
  `GET https://api.dexscreener.com/tokens/v1/solana/{addresses}` (up to 30 tokens per call)

## Development

```bash
python -m unittest discover -s tests -v
```

Tests run against recorded fixtures and never touch the network.

## Disclaimer

Not financial advice. High fee yield usually means high volatility; memecoin pools
can lose most of their value in minutes.
