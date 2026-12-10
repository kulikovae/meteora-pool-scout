# meteora-pool-scout

A small command-line scout for **Meteora DLMM** pools on Solana: it finds pools where
liquidity providers are earning the most fees relative to TVL right now.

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
# Top SOL pools by fees/TVL over the last 24h
pool-scout scan

# Pools that are hot right now: last hour's fee yield extrapolated to a day
pool-scout scan --sort pace --min-tvl 20000 --min-volume 200000

# Only some bin steps, as JSON
pool-scout scan --bin-step 80 --bin-step 100 --json
```

Example output:

```
#  Pair         Step    Fee      TVL  Vol 24h  Fees 24h  Fee/TVL 24h  Pace/day  Pool
-  -----------  ----  -----  -------  -------  --------  -----------  --------  ----------
1  NEWCOIN-SOL   125  2.00%   $15.0K  $400.0K     $6.0K        40.0%    144.0%  Pool..1111
2  BONKX-SOL     100  1.00%  $120.0K    $2.4M    $24.0K        20.0%     36.0%  Pool..1111

#1 https://app.meteora.ag/dlmm/PoolNewcoin111111111111111111111111111111111
#2 https://app.meteora.ag/dlmm/PoolBonkx11111111111111111111111111111111111
```

(The numbers above come from the test fixtures, not live data.)

### Metrics

| Column | Meaning |
|---|---|
| Fee/TVL 24h | fees earned by the pool in 24h divided by its TVL |
| Pace/day | the last hour's fees/TVL multiplied by 24: shows pools that are heating up |

## Configuration

Copy `pool-scout.example.toml` to `pool-scout.toml` (git-ignored) and adjust the
defaults. Command-line flags override the file.

## Data sources

- [Meteora DLMM API](https://docs.meteora.ag/developer-guides/dlmm/api-reference/overview):
  `GET https://dlmm.datapi.meteora.ag/pools`

## Development

```bash
python -m unittest discover -s tests -v
```

Tests run against recorded fixtures and never touch the network.

## Disclaimer

Not financial advice. High fee yield usually means high volatility; memecoin pools
can lose most of their value in minutes.
