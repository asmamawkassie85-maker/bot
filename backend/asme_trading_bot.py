# /// script
# requires-python = "==3.11.*"
# dependencies = [
#   "codewords-client==0.4.6",
#   "fastapi==0.116.1",
#   "httpx==0.28.1",
#   "solders==0.24.0",
#   "base58==2.1.1",
# ]
# [tool.env-checker]
# env_vars = [
#   "PORT=8000",
#   "LOGLEVEL=INFO",
#   "CODEWORDS_API_KEY",
#   "CODEWORDS_RUNTIME_URI",
#   "SOLANA_RPC_URL",
#   "SOLANA_PRIVATE_KEY",
# ]
# ///

import os
import json
import time
import base64
from typing import Optional
from json import JSONDecodeError
from datetime import datetime, timezone

import httpx
import base58
from solders.keypair import Keypair
from solders.transaction import VersionedTransaction

from codewords_client import logger, run_service, redis_client
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

# ============================================================
# CONSTANTS
# ============================================================
SOL_MINT = "So11111111111111111111111111111111111111112"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
LAMPORTS_PER_SOL = 1_000_000_000
DEXSCREENER_BASE = "https://api.dexscreener.com"
JUPITER_BASE = "https://api.jup.ag/swap/v1"
HTTP_TIMEOUT = 15

DEFAULT_SETTINGS = {
    "auto_trade_enabled": False,
    "max_trade_sol": 0.1,
    "daily_loss_limit_sol": 0.5,
    "take_profit_pct": 50.0,
    "stop_loss_pct": 15.0,
    "slippage_bps": 100,
    "priority_fee_lamports": 5_000_000,
    "min_liquidity_usd": 25000,
    "min_transactions": 50,
    "min_market_cap": 30000,
    "max_market_cap": 2000000,
    "blacklisted_tokens": [],
}


def _safe_float(val) -> Optional[float]:
    if val is None:
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


# ============================================================
# WALLET HELPERS
# ============================================================
def get_keypair() -> Keypair:
    raw = os.environ["SOLANA_PRIVATE_KEY"].strip()
    try:
        if raw.startswith("["):
            secret = bytes(json.loads(raw))
        else:
            secret = base58.b58decode(raw)
        return Keypair.from_bytes(secret)
    except Exception as exc:
        raise ValueError(f"Invalid SOLANA_PRIVATE_KEY: {exc}") from exc


def get_rpc_url() -> str:
    return os.environ["SOLANA_RPC_URL"].strip()


# ============================================================
# DEXSCREENER
# ============================================================
async def fetch_latest_tokens(client: httpx.AsyncClient) -> list[dict]:
    """Fetch latest Solana token profiles from DexScreener."""
    logger.info("Fetching latest token profiles from DexScreener")
    resp = await client.get(f"{DEXSCREENER_BASE}/token-profiles/latest/v1")
    resp.raise_for_status()
    tokens = [t for t in resp.json() if t.get("chainId") == "solana"]
    logger.info("Fetched Solana tokens", count=len(tokens))
    return tokens


async def get_token_pairs(client: httpx.AsyncClient, address: str) -> list[dict]:
    """Get detailed pair data for a Solana token address."""
    resp = await client.get(f"{DEXSCREENER_BASE}/tokens/v1/solana/{address}")
    resp.raise_for_status()
    data = resp.json()
    return data if isinstance(data, list) else data.get("pairs", [])


def apply_filters(pairs: list[dict], settings: dict) -> list[dict]:
    """Filter token pairs by liquidity, market cap, and transaction count thresholds."""
    blacklist = set(settings.get("blacklisted_tokens", []))
    filtered = []
    for p in pairs:
        addr = p.get("baseToken", {}).get("address", "")
        if addr in blacklist:
            continue
        liq = (p.get("liquidity") or {}).get("usd") or 0
        mcap = p.get("marketCap") or p.get("fdv") or 0
        txns = p.get("txns", {}).get("h24", {})
        total_txns = (txns.get("buys", 0) or 0) + (txns.get("sells", 0) or 0)
        if liq < settings.get("min_liquidity_usd", 25000):
            continue
        if total_txns < settings.get("min_transactions", 50):
            continue
        if mcap < settings.get("min_market_cap", 30000) or mcap > settings.get("max_market_cap", 2000000):
            continue
        p["_total_txns"] = total_txns
        p["_liquidity_usd"] = liq
        filtered.append(p)
    return filtered


# ============================================================
# TOKEN SAFETY
# ============================================================
async def check_token_safety(client: httpx.AsyncClient, mint: str) -> dict:
    """Check token safety via Solana RPC (mint/freeze authority analysis)."""
    payload = {"jsonrpc": "2.0", "id": 1, "method": "getAccountInfo", "params": [mint, {"encoding": "jsonParsed"}]}
    resp = await client.post(get_rpc_url(), json=payload)
    resp.raise_for_status()
    value = resp.json().get("result", {}).get("value")
    if not value:
        return {"safe": False, "risks": ["Account not found"], "mint_authority": None, "freeze_authority": None}
    info = value.get("data", {}).get("parsed", {}).get("info", {})
    mint_auth = info.get("mintAuthority")
    freeze_auth = info.get("freezeAuthority")
    risks = []
    if mint_auth:
        risks.append("Mint authority active")
    if freeze_auth:
        risks.append("Freeze authority active")
    return {"safe": len(risks) == 0, "risks": risks, "mint_authority": mint_auth, "freeze_authority": freeze_auth}


# ============================================================
# JUPITER SWAP
# ============================================================
async def get_jupiter_quote(client: httpx.AsyncClient, input_mint: str, output_mint: str, amount: int, slippage_bps: int = 100) -> dict:
    """Get optimal swap quote from Jupiter Aggregator."""
    logger.debug("Getting Jupiter quote", input_mint=input_mint[:8], output_mint=output_mint[:8], amount=amount)
    resp = await client.get(f"{JUPITER_BASE}/quote", params={"inputMint": input_mint, "outputMint": output_mint, "amount": str(amount), "slippageBps": str(slippage_bps)})
    resp.raise_for_status()
    return resp.json()


async def execute_swap(client: httpx.AsyncClient, quote: dict, kp: Keypair, priority_fee: int = 5_000_000) -> dict:
    """Execute Jupiter swap: get transaction, sign with keypair, send to Solana RPC."""
    logger.info("Executing Jupiter swap", user_pubkey=str(kp.pubkey())[:8])
    swap_resp = await client.post(f"{JUPITER_BASE}/swap", json={
        "quoteResponse": quote, "userPublicKey": str(kp.pubkey()), "wrapAndUnwrapSol": True,
        "prioritizationFeeLamports": {"priorityLevelWithMaxLamports": {"maxLamports": priority_fee, "priorityLevel": "veryHigh"}},
    })
    swap_resp.raise_for_status()
    swap_data = swap_resp.json()
    if "swapTransaction" not in swap_data:
        logger.warning("Jupiter swap returned no transaction", response=json.dumps(swap_data)[:200])
        raise RuntimeError(f"Jupiter swap error: {json.dumps(swap_data)[:200]}")
    tx_bytes = base64.b64decode(swap_data["swapTransaction"])
    tx = VersionedTransaction.from_bytes(tx_bytes)
    signed = VersionedTransaction(tx.message, [kp])
    send_resp = await client.post(get_rpc_url(), json={
        "jsonrpc": "2.0", "id": 1, "method": "sendTransaction",
        "params": [base64.b64encode(bytes(signed)).decode(), {"encoding": "base64", "skipPreflight": True, "maxRetries": 3}],
    })
    send_resp.raise_for_status()
    result = send_resp.json()
    if "error" in result:
        logger.warning("Solana RPC error", error=str(result['error'])[:200])
        raise RuntimeError(f"RPC error: {result['error']}")
    sig = result.get("result", "")
    logger.info("Swap executed", signature=sig[:16])
    return {"signature": sig, "explorer_url": f"https://solscan.io/tx/{sig}"}


# ============================================================
# REDIS STATE
# ============================================================
async def get_settings() -> dict:
    """Load user bot settings from Redis, falling back to defaults."""
    async with redis_client() as (redis, ns):
        raw = await redis.get(f"{ns}:asme:settings")
    return json.loads(raw) if raw else DEFAULT_SETTINGS.copy()

async def save_settings(settings: dict):
    async with redis_client() as (redis, ns):
        await redis.set(f"{ns}:asme:settings", json.dumps(settings))

async def get_positions() -> list[dict]:
    async with redis_client() as (redis, ns):
        raw = await redis.get(f"{ns}:asme:positions")
    return json.loads(raw) if raw else []

async def save_positions(positions: list[dict]):
    async with redis_client() as (redis, ns):
        await redis.set(f"{ns}:asme:positions", json.dumps(positions))

async def log_trade(trade: dict):
    async with redis_client() as (redis, ns):
        raw = await redis.get(f"{ns}:asme:trades")
        trades = json.loads(raw) if raw else []
        trades.append(trade)
        if len(trades) > 500:
            trades = trades[-500:]
        await redis.set(f"{ns}:asme:trades", json.dumps(trades))

async def get_daily_loss() -> float:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    async with redis_client() as (redis, ns):
        raw = await redis.get(f"{ns}:asme:daily_loss:{today}")
    return float(raw) if raw else 0.0

async def add_daily_loss(amount: float):
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    async with redis_client() as (redis, ns):
        key = f"{ns}:asme:daily_loss:{today}"
        current = float(await redis.get(key) or 0)
        await redis.set(key, str(current + amount))
        await redis.expire(key, 172800)


# ============================================================
# RISK MANAGEMENT
# ============================================================
async def check_risk(token: str, trade_sol: float, settings: dict) -> dict:
    """Pre-trade risk check: max trade size, daily loss limit, blacklist."""
    errors = []
    if trade_sol > settings.get("max_trade_sol", 0.1):
        errors.append(f"Exceeds max trade size ({settings['max_trade_sol']} SOL)")
    daily_loss = await get_daily_loss()
    if daily_loss >= settings.get("daily_loss_limit_sol", 0.5):
        errors.append(f"Daily loss limit reached ({daily_loss:.4f} SOL)")
    if token in settings.get("blacklisted_tokens", []):
        errors.append("Token blacklisted")
    return {"approved": len(errors) == 0, "errors": errors}


# ============================================================
# API MODELS
# ============================================================
class TokenInfo(BaseModel):
    name: str = Field(default="", description="Token name")
    symbol: str = Field(default="", description="Token ticker symbol")
    address: str = Field(default="", description="Token mint address")
    price_usd: Optional[float] = Field(default=None, description="Current price in USD")
    market_cap: Optional[float] = Field(default=None, description="Market capitalization in USD")
    liquidity_usd: Optional[float] = Field(default=None, description="Liquidity pool value in USD")
    total_txns_24h: int = Field(default=0, description="Total transactions in last 24h")
    volume_24h: Optional[float] = Field(default=None, description="24h trading volume in USD")
    price_change_24h: Optional[float] = Field(default=None, description="Price change % in last 24h")
    pair_address: str = Field(default="", description="DEX pair address")
    dex: str = Field(default="", description="DEX where token is traded")
    safe: Optional[bool] = Field(default=None, description="Whether token passed safety checks")
    risks: list[str] = Field(default=[], description="List of identified risk factors")

class FetchTokensRequest(BaseModel):
    include_safety_check: bool = Field(default=False, description="Run on-chain safety analysis (slower)")

class FetchTokensResponse(BaseModel):
    tokens: list[TokenInfo] = []
    total_found: int = 0
    total_after_filter: int = 0
    fetch_time_ms: int = 0

class TradeRequest(BaseModel):
    token_address: str = Field(..., description="Token mint address")
    amount_sol: float = Field(default=0.1, description="Amount in SOL", gt=0, le=1.0)
    slippage_bps: int = Field(default=100, description="Slippage (basis points)", ge=10, le=1000)

class TradeResponse(BaseModel):
    success: bool = Field(default=False, description="Whether the trade was successful")
    signature: str = Field(default="", description="Solana transaction signature")
    explorer_url: str = Field(default="", description="Solscan explorer URL for the transaction")
    amount_sol: float = Field(default=0, description="SOL amount involved in the trade")
    token_address: str = Field(default="", description="Token mint address")
    side: str = Field(default="", description="Trade side: buy or sell")
    message: str = Field(default="", description="Human-readable trade result message")

class PositionInfo(BaseModel):
    token_address: str = Field(default="", description="Token mint address")
    token_name: str = Field(default="", description="Token name")
    token_symbol: str = Field(default="", description="Token symbol")
    buy_price_usd: float = Field(default=0, description="Total USD value at purchase")
    current_price_usd: Optional[float] = Field(default=None, description="Current token price in USD")
    amount_tokens: float = Field(default=0, description="Number of tokens held")
    amount_sol_invested: float = Field(default=0, description="SOL amount invested")
    pnl_pct: Optional[float] = Field(default=None, description="Profit/loss percentage")
    bought_at: str = Field(default="", description="Purchase timestamp (ISO 8601)")
    tx_signature: str = Field(default="", description="Buy transaction signature")

class PositionsResponse(BaseModel):
    positions: list[PositionInfo] = Field(default=[], description="List of open positions")
    total_invested_sol: float = Field(default=0, description="Total SOL invested across all positions")

class SettingsRequest(BaseModel):
    auto_trade_enabled: Optional[bool] = None
    max_trade_sol: Optional[float] = Field(default=None, gt=0, le=5.0)
    daily_loss_limit_sol: Optional[float] = Field(default=None, gt=0, le=10.0)
    take_profit_pct: Optional[float] = Field(default=None, gt=0, le=1000)
    stop_loss_pct: Optional[float] = Field(default=None, gt=0, le=100)
    slippage_bps: Optional[int] = Field(default=None, ge=10, le=1000)
    min_liquidity_usd: Optional[float] = Field(default=None, ge=0)
    min_transactions: Optional[int] = Field(default=None, ge=0)
    min_market_cap: Optional[float] = Field(default=None, ge=0)
    max_market_cap: Optional[float] = Field(default=None, ge=0)

class SettingsResponse(BaseModel):
    settings: dict = Field(default={}, description="Current bot configuration settings")
    message: str = Field(default="", description="Status message")

class WalletResponse(BaseModel):
    public_key: str = Field(default="", description="Wallet public key")
    balance_sol: float = Field(default=0, description="SOL balance")
    balance_usd: Optional[float] = Field(default=None, description="Estimated USD value of SOL balance")

class SafetyRequest(BaseModel):
    token_address: str = Field(..., description="Token mint address")

class SafetyResponse(BaseModel):
    token_address: str = Field(default="", description="Token mint address")
    safe: bool = Field(default=False, description="Whether the token is considered safe")
    risks: list[str] = Field(default=[], description="List of identified risks")
    mint_authority: Optional[str] = Field(default=None, description="Mint authority address (None = safe)")
    freeze_authority: Optional[str] = Field(default=None, description="Freeze authority address (None = safe)")


# ============================================================
# FASTAPI APP
# ============================================================
app = FastAPI(title="ASME Trading Bot", description="Solana meme coin trading bot", version="1.0.0")


@app.post("/", response_model=FetchTokensResponse)
async def fetch_tokens(request: FetchTokensRequest):
    """Fetch and filter latest Solana meme coins."""
    start = time.time()
    settings = await get_settings()
    logger.info("STEPLOG START fetchtokens")
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
        raw_tokens = await fetch_latest_tokens(client)
        all_pairs = []
        for token in raw_tokens[:30]:
            addr = token.get("tokenAddress", "")
            if not addr:
                continue
            try:
                pairs = await get_token_pairs(client, addr)
                all_pairs.extend(pairs)
            except (httpx.RequestError, httpx.HTTPStatusError) as e:
                logger.warning("Failed to fetch pairs for token", address=addr[:12], error=str(e)[:80])
                continue
        total_found = len(all_pairs)
        logger.info("STEPLOG START filtertokens")
        filtered = apply_filters(all_pairs, settings)
        result_tokens = []
        for p in filtered[:50]:
            bt = p.get("baseToken", {})
            ti = TokenInfo(
                name=bt.get("name", "Unknown"), symbol=bt.get("symbol", "?"),
                address=bt.get("address", ""),
                price_usd=_safe_float(p.get("priceUsd")),
                market_cap=_safe_float(p.get("marketCap") or p.get("fdv")),
                liquidity_usd=_safe_float((p.get("liquidity") or {}).get("usd")),
                total_txns_24h=p.get("_total_txns", 0),
                volume_24h=_safe_float((p.get("volume") or {}).get("h24")),
                price_change_24h=_safe_float((p.get("priceChange") or {}).get("h24")),
                pair_address=p.get("pairAddress", ""), dex=p.get("dexId", ""),
            )
            if request.include_safety_check and ti.address:
                logger.info("STEPLOG START safetycheck")
                try:
                    safety = await check_token_safety(client, ti.address)
                    ti.safe = safety["safe"]
                    ti.risks = safety.get("risks", [])
                except (httpx.RequestError, httpx.HTTPStatusError, KeyError) as e:
                    logger.warning("Safety check failed for token", address=ti.address[:12], error=str(e)[:80])
            result_tokens.append(ti)
    elapsed_ms = int((time.time() - start) * 1000)
    logger.info("Token fetch complete", total_found=total_found, filtered=len(result_tokens), elapsed_ms=elapsed_ms)
    return FetchTokensResponse(tokens=result_tokens, total_found=total_found, total_after_filter=len(result_tokens), fetch_time_ms=elapsed_ms)


@app.post("/trade/buy", response_model=TradeResponse)
async def trade_buy(request: TradeRequest):
    """Buy a token with SOL via Jupiter."""
    logger.info("STEPLOG START riskcheck")
    logger.info("Buy trade requested", token=request.token_address[:12], amount_sol=request.amount_sol)
    settings = await get_settings()
    risk = await check_risk(request.token_address, request.amount_sol, settings)
    if not risk["approved"]:
        logger.warning("Buy rejected by risk check", errors=risk["errors"])
        raise HTTPException(status_code=400, detail="Risk check failed: " + "; ".join(risk["errors"]))
    logger.info("STEPLOG START tradeexec")
    kp = get_keypair()
    async with httpx.AsyncClient(timeout=30) as client:
        quote = await get_jupiter_quote(client, SOL_MINT, request.token_address, int(request.amount_sol * LAMPORTS_PER_SOL), request.slippage_bps)
        result = await execute_swap(client, quote, kp, settings.get("priority_fee_lamports", 5_000_000))
    logger.info("STEPLOG START pnltrack")
    out_amount = int(quote.get("outAmount", 0))
    await log_trade({"side": "buy", "token": request.token_address, "sol": request.amount_sol, "tokens": out_amount, "sig": result["signature"], "ts": datetime.now(timezone.utc).isoformat()})
    positions = await get_positions()
    positions.append({"token_address": request.token_address, "amount_sol_invested": request.amount_sol, "amount_tokens": out_amount, "buy_price_usd": _safe_float(quote.get("swapUsdValue")) or 0, "bought_at": datetime.now(timezone.utc).isoformat(), "tx_signature": result["signature"]})
    await save_positions(positions)
    return TradeResponse(success=True, signature=result["signature"], explorer_url=result["explorer_url"], amount_sol=request.amount_sol, token_address=request.token_address, side="buy", message=f"Bought with {request.amount_sol} SOL")


@app.post("/trade/sell", response_model=TradeResponse)
async def trade_sell(request: TradeRequest):
    """Sell a token back to SOL via Jupiter."""
    logger.info("STEPLOG START tradeexec")
    logger.info("Sell trade requested", token=request.token_address[:12])
    positions = await get_positions()
    pos = next((p for p in positions if p["token_address"] == request.token_address), None)
    if not pos:
        raise HTTPException(status_code=404, detail="No position found for this token")
    sell_amount = pos.get("amount_tokens", 0)
    if sell_amount <= 0:
        raise HTTPException(status_code=400, detail="No tokens to sell")
    kp = get_keypair()
    settings = await get_settings()
    async with httpx.AsyncClient(timeout=30) as client:
        quote = await get_jupiter_quote(client, request.token_address, SOL_MINT, sell_amount, request.slippage_bps)
        result = await execute_swap(client, quote, kp, settings.get("priority_fee_lamports", 5_000_000))
    logger.info("STEPLOG START pnltrack")
    sol_received = int(quote.get("outAmount", 0)) / LAMPORTS_PER_SOL
    pnl = sol_received - pos["amount_sol_invested"]
    if pnl < 0:
        await add_daily_loss(abs(pnl))
    await log_trade({"side": "sell", "token": request.token_address, "sol_received": sol_received, "pnl": pnl, "sig": result["signature"], "ts": datetime.now(timezone.utc).isoformat()})
    positions = [p for p in positions if p["token_address"] != request.token_address]
    await save_positions(positions)
    return TradeResponse(success=True, signature=result["signature"], explorer_url=result["explorer_url"], amount_sol=sol_received, token_address=request.token_address, side="sell", message=f"Sold for {sol_received:.4f} SOL (PnL: {pnl:+.4f})")


@app.get("/positions", response_model=PositionsResponse)
async def positions_endpoint():
    """Get open positions with current PnL."""
    positions = await get_positions()
    result = []
    total_invested = 0.0
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
        for pos in positions:
            addr = pos.get("token_address", "")
            current_price = None
            try:
                pairs = await get_token_pairs(client, addr)
                if pairs:
                    current_price = _safe_float(pairs[0].get("priceUsd"))
            except (httpx.RequestError, httpx.HTTPStatusError) as e:
                logger.warning("Failed to get current price", token=addr[:12], error=str(e)[:80])
            invested = pos.get("amount_sol_invested", 0)
            total_invested += invested
            pnl_pct = None
            if current_price and pos.get("buy_price_usd") and pos["buy_price_usd"] > 0:
                current_val = current_price * pos.get("amount_tokens", 0)
                pnl_pct = ((current_val - pos["buy_price_usd"]) / pos["buy_price_usd"]) * 100
            result.append(PositionInfo(
                token_address=addr, buy_price_usd=pos.get("buy_price_usd", 0),
                current_price_usd=current_price, amount_tokens=pos.get("amount_tokens", 0),
                amount_sol_invested=invested, pnl_pct=pnl_pct,
                bought_at=pos.get("bought_at", ""), tx_signature=pos.get("tx_signature", ""),
            ))
    return PositionsResponse(positions=result, total_invested_sol=total_invested)


@app.post("/settings", response_model=SettingsResponse)
async def update_settings(request: SettingsRequest):
    """Update bot settings."""
    settings = await get_settings()
    settings.update(request.model_dump(exclude_none=True))
    await save_settings(settings)
    return SettingsResponse(settings=settings, message="Settings updated")


@app.get("/settings", response_model=SettingsResponse)
async def read_settings():
    """Read current settings."""
    return SettingsResponse(settings=await get_settings(), message="Current settings")


@app.get("/wallet", response_model=WalletResponse)
async def wallet_info():
    """Get wallet balance."""
    kp = get_keypair()
    pubkey = str(kp.pubkey())
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
        resp = await client.post(get_rpc_url(), json={"jsonrpc": "2.0", "id": 1, "method": "getBalance", "params": [pubkey]})
        resp.raise_for_status()
        bal = resp.json().get("result", {}).get("value", 0) / LAMPORTS_PER_SOL
        sol_price = None
        try:
            q = await client.get(f"{JUPITER_BASE}/quote", params={"inputMint": SOL_MINT, "outputMint": USDC_MINT, "amount": str(LAMPORTS_PER_SOL), "slippageBps": "50"})
            if q.status_code == 200:
                sol_price = int(q.json().get("outAmount", 0)) / 1_000_000
        except Exception:
            pass
    return WalletResponse(public_key=pubkey, balance_sol=bal, balance_usd=bal * sol_price if sol_price else None)


@app.post("/safety", response_model=SafetyResponse)
async def safety_endpoint(request: SafetyRequest):
    """Check token safety."""
    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
        r = await check_token_safety(client, request.token_address)
    return SafetyResponse(token_address=request.token_address, safe=r["safe"], risks=r.get("risks", []), mint_authority=r.get("mint_authority"), freeze_authority=r.get("freeze_authority"))


@app.get("/trades")
async def trade_history():
    """Get trade history."""
    async with redis_client() as (redis, ns):
        raw = await redis.get(f"{ns}:asme:trades")
    trades = json.loads(raw) if raw else []
    return {"trades": trades, "total": len(trades)}


@app.post("/auto-trade/execute")
async def auto_trade_execute():
    """Execute one auto-trade cycle."""
    settings = await get_settings()
    logger.info("STEPLOG START autotrade")
    if not settings.get("auto_trade_enabled"):
        return {"message": "Auto-trade disabled", "actions": []}
    kp = get_keypair()
    actions = []
    positions = await get_positions()
    async with httpx.AsyncClient(timeout=30) as client:
        # Check sell conditions on existing positions
        for pos in list(positions):
            addr = pos.get("token_address", "")
            try:
                pairs = await get_token_pairs(client, addr)
                if not pairs:
                    continue
                cp = _safe_float(pairs[0].get("priceUsd"))
                liq = _safe_float((pairs[0].get("liquidity") or {}).get("usd"))
                if cp and pos.get("buy_price_usd", 0) > 0:
                    cur_val = cp * pos.get("amount_tokens", 0)
                    pnl_pct = ((cur_val - pos["buy_price_usd"]) / pos["buy_price_usd"]) * 100
                    sell_reason = None
                    if pnl_pct >= settings.get("take_profit_pct", 50):
                        sell_reason = f"TP hit: {pnl_pct:.1f}%"
                    elif pnl_pct <= -settings.get("stop_loss_pct", 15):
                        sell_reason = f"SL hit: {pnl_pct:.1f}%"
                    elif liq and liq < settings.get("min_liquidity_usd", 25000) * 0.5:
                        sell_reason = f"Low liquidity: ${liq:.0f}"
                    if sell_reason:
                        logger.info("Auto-sell triggered", token=addr[:12], reason=sell_reason)
                        try:
                            q = await get_jupiter_quote(client, addr, SOL_MINT, pos["amount_tokens"], settings.get("slippage_bps", 100))
                            r = await execute_swap(client, q, kp)
                            sol_out = int(q.get("outAmount", 0)) / LAMPORTS_PER_SOL
                            pnl = sol_out - pos["amount_sol_invested"]
                            if pnl < 0:
                                await add_daily_loss(abs(pnl))
                            await log_trade({"side": "auto_sell", "token": addr, "reason": sell_reason, "sol": sol_out, "pnl": pnl, "sig": r["signature"], "ts": datetime.now(timezone.utc).isoformat()})
                            positions = [p for p in positions if p["token_address"] != addr]
                            actions.append({"action": "sell", "token": addr, "reason": sell_reason, "tx": r["signature"]})
                        except (httpx.RequestError, httpx.HTTPStatusError, RuntimeError) as e:
                            logger.warning("Auto-sell failed", token=addr[:12], error=str(e)[:100])
                            actions.append({"action": "sell_failed", "token": addr, "error": str(e)[:100]})
            except (httpx.RequestError, httpx.HTTPStatusError) as e:
                logger.warning("Failed to check position", token=addr[:12], error=str(e)[:80])
                continue
        # Scan for buy opportunities
        existing = {p["token_address"] for p in positions}
        raw_tokens = await fetch_latest_tokens(client)
        for token in raw_tokens[:20]:
            addr = token.get("tokenAddress", "")
            if not addr or addr in existing:
                continue
            try:
                pairs = await get_token_pairs(client, addr)
                filtered = apply_filters(pairs, settings)
                if not filtered:
                    continue
                safety = await check_token_safety(client, addr)
                if not safety["safe"]:
                    continue
                trade_sol = settings.get("max_trade_sol", 0.1)
                risk = await check_risk(addr, trade_sol, settings)
                if not risk["approved"]:
                    continue
                logger.info("Auto-buy triggered", token=addr[:12], sol=trade_sol)
                q = await get_jupiter_quote(client, SOL_MINT, addr, int(trade_sol * LAMPORTS_PER_SOL), settings.get("slippage_bps", 100))
                r = await execute_swap(client, q, kp)
                out = int(q.get("outAmount", 0))
                positions.append({"token_address": addr, "amount_sol_invested": trade_sol, "amount_tokens": out, "buy_price_usd": _safe_float(q.get("swapUsdValue")) or 0, "bought_at": datetime.now(timezone.utc).isoformat(), "tx_signature": r["signature"]})
                await log_trade({"side": "auto_buy", "token": addr, "sol": trade_sol, "sig": r["signature"], "ts": datetime.now(timezone.utc).isoformat()})
                actions.append({"action": "buy", "token": addr, "sol": trade_sol, "tx": r["signature"]})
                existing.add(addr)
            except (httpx.RequestError, httpx.HTTPStatusError, RuntimeError) as e:
                logger.warning("Auto-buy failed", token=addr[:12], error=str(e)[:100])
                actions.append({"action": "buy_failed", "token": addr, "error": str(e)[:100]})
    await save_positions(positions)
    return {"message": f"Cycle complete: {len(actions)} actions", "actions": actions}


if __name__ == "__main__":
    run_service(app)
