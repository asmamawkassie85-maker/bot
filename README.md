# ASME — Solana Meme Coin Trading Bot

Full-stack Web3 trading bot for Solana meme coins.

## Project Structure

```
backend/
  asme_trading_bot.py       # Python FastAPI backend (624 lines)

frontend/
  app/
    globals.css             # Dark OLED theme + Fira Code/Sans fonts
    layout.tsx              # Root layout
    page.tsx                # Dashboard (tokens, positions, history, settings)
    api/trading/route.ts    # API proxy to CodeWords backend
```

## Features

- **Token Discovery** — DexScreener API with auto-filters (liquidity >$25K, mcap $30K-$2M, txns >50)
- **Trade Execution** — Jupiter Aggregator swaps with slippage control & priority fees
- **Safety Analysis** — On-chain mint/freeze authority checks via Solana RPC
- **Risk Management** — Max trade size (0.1 SOL), daily loss limit, token blacklist
- **Auto-Trading** — Take profit (+50%), stop loss (-15%), low liquidity exit
- **Portfolio** — Position tracking with live PnL calculation
- **Dashboard** — Dark OLED theme, real-time token feed (5s refresh), 4 tabs

## Tech Stack

| Layer      | Technology |
|------------|------------|
| Backend    | Python 3.11, FastAPI, httpx, solders, base58 |
| Frontend   | Next.js 16, TypeScript, Tailwind CSS 4, shadcn/ui |
| Blockchain | Solana Web3, Jupiter Aggregator v1, DexScreener API |
| State      | Redis (positions, trades, settings) |

## API Endpoints (Backend)

| Method | Path | Description |
|--------|------|-------------|
| POST | `/` | Fetch & filter new Solana tokens |
| POST | `/trade/buy` | Buy token with SOL via Jupiter |
| POST | `/trade/sell` | Sell token back to SOL |
| GET | `/positions` | Open positions with live PnL |
| POST/GET | `/settings` | Bot settings (auto-trade, risk, filters) |
| GET | `/wallet` | Wallet balance (SOL + USD) |
| POST | `/safety` | Token safety check |
| POST | `/auto-trade/execute` | Run one auto-trade cycle |
| GET | `/trades` | Trade history |

## Environment Variables

```
SOLANA_RPC_URL=<your Solana RPC endpoint>
SOLANA_PRIVATE_KEY=<base58 encoded private key>
CODEWORDS_API_KEY=<CodeWords API key>
CODEWORDS_RUNTIME_URI=<CodeWords runtime URL>
```

## Live URLs

- **Dashboard**: https://asme.codewords.run
- **Backend API**: CodeWords service `asme_trading_bot_20db32ea`
