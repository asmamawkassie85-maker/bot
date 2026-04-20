"use client";
import { useState, useEffect, useCallback } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Badge } from "@/components/ui/badge";
import { Switch } from "@/components/ui/switch";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Wallet, RefreshCw, TrendingUp, TrendingDown, Shield, Zap, Settings, Activity, AlertTriangle } from "lucide-react";

interface Token { name: string; symbol: string; address: string; price_usd: number | null; market_cap: number | null; liquidity_usd: number | null; total_txns_24h: number; volume_24h: number | null; price_change_24h: number | null; pair_address: string; dex: string; safe: boolean | null; risks: string[]; }
interface Position { token_address: string; token_name: string; token_symbol: string; buy_price_usd: number; current_price_usd: number | null; amount_tokens: number; amount_sol_invested: number; pnl_pct: number | null; bought_at: string; tx_signature: string; }
interface WalletInfo { public_key: string; balance_sol: number; balance_usd: number | null; }
interface BotSettings { auto_trade_enabled: boolean; max_trade_sol: number; daily_loss_limit_sol: number; take_profit_pct: number; stop_loss_pct: number; slippage_bps: number; min_liquidity_usd: number; min_transactions: number; min_market_cap: number; max_market_cap: number; }

async function api(action: string, params: Record<string, unknown> = {}) {
  const res = await fetch("/api/trading", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action, ...params }) });
  return res.json();
}
async function apiGet(action: string) { return (await fetch(`/api/trading?action=${action}`)).json(); }
function fmt(n: number | null | undefined, prefix = "$", decimals = 2): string {
  if (n == null) return "\u2014";
  if (Math.abs(n) >= 1e6) return `${prefix}${(n / 1e6).toFixed(1)}M`;
  if (Math.abs(n) >= 1e3) return `${prefix}${(n / 1e3).toFixed(1)}K`;
  return `${prefix}${n.toFixed(decimals)}`;
}

export default function Dashboard() {
  const [tokens, setTokens] = useState<Token[]>([]);
  const [positions, setPositions] = useState<Position[]>([]);
  const [wallet, setWallet] = useState<WalletInfo | null>(null);
  const [settings, setSettings] = useState<BotSettings | null>(null);
  const [trades, setTrades] = useState<{ trades: unknown[]; total: number }>({ trades: [], total: 0 });
  const [loading, setLoading] = useState(false);
  const [lastFetch, setLastFetch] = useState<string>("");
  const [tradeAmount, setTradeAmount] = useState("0.1");
  const [slippage, setSlippage] = useState("100");
  const [tradingToken, setTradingToken] = useState<Token | null>(null);
  const [tradeResult, setTradeResult] = useState<string>("");
  const [autoTrading, setAutoTrading] = useState(false);
  const [fetchMs, setFetchMs] = useState(0);
  const [totalFound, setTotalFound] = useState(0);

  const fetchTokens = useCallback(async () => { setLoading(true); try { const data = await api("fetch_tokens", { include_safety_check: false }); if (data.tokens) { setTokens(data.tokens); setFetchMs(data.fetch_time_ms || 0); setTotalFound(data.total_found || 0); } setLastFetch(new Date().toLocaleTimeString()); } catch (e) { console.error(e); } setLoading(false); }, []);
  const fetchPositions = useCallback(async () => { try { const data = await apiGet("positions"); if (data.positions) setPositions(data.positions); } catch (e) { console.error(e); } }, []);
  const fetchWallet = useCallback(async () => { try { const data = await apiGet("wallet"); if (data.public_key) setWallet(data); } catch (e) { console.error(e); } }, []);
  const fetchSettings = useCallback(async () => { try { const data = await apiGet("settings"); if (data.settings) { setSettings(data.settings); setAutoTrading(data.settings.auto_trade_enabled || false); } } catch (e) { console.error(e); } }, []);
  const fetchTrades = useCallback(async () => { try { const data = await apiGet("trades"); if (data.trades) setTrades(data); } catch (e) { console.error(e); } }, []);

  useEffect(() => { fetchTokens(); fetchWallet(); fetchSettings(); fetchPositions(); fetchTrades(); const i1 = setInterval(fetchTokens, 5000); const i2 = setInterval(fetchPositions, 15000); return () => { clearInterval(i1); clearInterval(i2); }; }, [fetchTokens, fetchPositions, fetchWallet, fetchSettings, fetchTrades]);

  const handleBuy = async (token: Token) => { setTradeResult(""); try { const data = await api("buy", { token_address: token.address, amount_sol: parseFloat(tradeAmount), slippage_bps: parseInt(slippage) }); setTradeResult(data.message || data.error || JSON.stringify(data)); if (data.success) { fetchPositions(); fetchWallet(); fetchTrades(); } } catch (e) { setTradeResult("Trade failed: " + String(e)); } };
  const handleSell = async (addr: string) => { try { const data = await api("sell", { token_address: addr, slippage_bps: parseInt(slippage) }); setTradeResult(data.message || data.error || JSON.stringify(data)); if (data.success) { fetchPositions(); fetchWallet(); fetchTrades(); } } catch (e) { setTradeResult("Sell failed: " + String(e)); } };
  const toggleAutoTrade = async () => { const v = !autoTrading; setAutoTrading(v); await api("update_settings", { auto_trade_enabled: v }); fetchSettings(); };

  return (
    <div className="min-h-screen bg-[#0a0a0f] p-4 md:p-6">
      <div className="flex items-center justify-between mb-6">
        <div className="flex items-center gap-3"><Zap className="h-8 w-8 text-primary" /><div><h1 className="text-2xl font-bold font-mono text-white">ASME</h1><p className="text-xs text-muted-foreground">Solana Meme Coin Trading Bot</p></div></div>
        <div className="flex items-center gap-3">
          {wallet && (<div className="flex items-center gap-2 bg-card border border-border rounded-lg px-3 py-2"><Wallet className="h-4 w-4 text-primary" /><span className="font-mono text-sm">{wallet.balance_sol.toFixed(4)} SOL</span>{wallet.balance_usd != null && <span className="text-xs text-muted-foreground">(${wallet.balance_usd.toFixed(2)})</span>}</div>)}
          <Badge variant={autoTrading ? "default" : "secondary"} className="cursor-pointer" onClick={toggleAutoTrade}>{autoTrading ? "Auto ON" : "Auto OFF"}</Badge>
        </div>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-6">
        <Card className="bg-card border-border"><CardContent className="p-4"><p className="text-xs text-muted-foreground">Tokens Scanned</p><p className="text-2xl font-mono font-bold text-white">{totalFound}</p></CardContent></Card>
        <Card className="bg-card border-border"><CardContent className="p-4"><p className="text-xs text-muted-foreground">Filtered</p><p className="text-2xl font-mono font-bold text-primary">{tokens.length}</p></CardContent></Card>
        <Card className="bg-card border-border"><CardContent className="p-4"><p className="text-xs text-muted-foreground">Open Positions</p><p className="text-2xl font-mono font-bold text-accent">{positions.length}</p></CardContent></Card>
        <Card className="bg-card border-border"><CardContent className="p-4"><p className="text-xs text-muted-foreground">Fetch Time</p><p className="text-2xl font-mono font-bold">{fetchMs}ms</p></CardContent></Card>
      </div>
      <Tabs defaultValue="tokens" className="w-full">
        <TabsList className="bg-card border border-border mb-4"><TabsTrigger value="tokens"><Activity className="h-4 w-4 mr-1" />Tokens</TabsTrigger><TabsTrigger value="positions"><TrendingUp className="h-4 w-4 mr-1" />Positions</TabsTrigger><TabsTrigger value="history"><RefreshCw className="h-4 w-4 mr-1" />History</TabsTrigger><TabsTrigger value="settings"><Settings className="h-4 w-4 mr-1" />Settings</TabsTrigger></TabsList>
        <TabsContent value="tokens">
          <div className="flex items-center justify-between mb-4"><p className="text-sm text-muted-foreground">Live token feed \u2022 Updated: {lastFetch}</p><Button size="sm" variant="outline" onClick={fetchTokens} disabled={loading}><RefreshCw className={`h-4 w-4 mr-1 ${loading ? "animate-spin" : ""}`} /> Refresh</Button></div>
          <div className="overflow-x-auto"><table className="w-full text-sm"><thead><tr className="border-b border-border text-muted-foreground text-xs"><th className="text-left p-3">Token</th><th className="text-right p-3">Price</th><th className="text-right p-3">MCap</th><th className="text-right p-3">Liquidity</th><th className="text-right p-3">Txns 24h</th><th className="text-right p-3">24h %</th><th className="text-right p-3">DEX</th><th className="text-center p-3">Action</th></tr></thead>
          <tbody>{tokens.length === 0 && (<tr><td colSpan={8} className="text-center p-8 text-muted-foreground">{loading ? "Scanning Solana tokens..." : "No tokens match filters"}</td></tr>)}
          {tokens.map((t, i) => (<tr key={t.address + i} className="border-b border-border/50 hover:bg-secondary/30 transition-colors"><td className="p-3"><div className="font-semibold text-white">{t.name}</div><div className="text-xs text-muted-foreground font-mono">{t.symbol}</div></td><td className="text-right p-3 font-mono">{t.price_usd != null ? `$${t.price_usd.toFixed(8)}` : "\u2014"}</td><td className="text-right p-3 font-mono">{fmt(t.market_cap)}</td><td className="text-right p-3 font-mono">{fmt(t.liquidity_usd)}</td><td className="text-right p-3 font-mono">{t.total_txns_24h.toLocaleString()}</td><td className={`text-right p-3 font-mono font-bold ${(t.price_change_24h ?? 0) >= 0 ? "text-green-400" : "text-red-400"}`}>{t.price_change_24h != null ? `${t.price_change_24h > 0 ? "+" : ""}${t.price_change_24h.toFixed(1)}%` : "\u2014"}</td><td className="text-right p-3"><Badge variant="secondary" className="text-xs">{t.dex}</Badge></td><td className="text-center p-3"><Dialog><DialogTrigger asChild><Button size="sm" className="bg-green-600 hover:bg-green-700 text-white" onClick={() => { setTradingToken(t); setTradeResult(""); }}>Buy</Button></DialogTrigger><DialogContent className="bg-card border-border"><DialogHeader><DialogTitle className="font-mono">Buy {tradingToken?.symbol || t.symbol}</DialogTitle></DialogHeader><div className="space-y-4"><div><label className="text-xs text-muted-foreground">Amount (SOL)</label><Input value={tradeAmount} onChange={e => setTradeAmount(e.target.value)} className="font-mono" /></div><div><label className="text-xs text-muted-foreground">Slippage (bps)</label><Input value={slippage} onChange={e => setSlippage(e.target.value)} className="font-mono" /></div><Button className="w-full bg-green-600 hover:bg-green-700" onClick={() => handleBuy(tradingToken || t)}>Confirm Buy</Button>{tradeResult && <p className="text-xs text-muted-foreground bg-secondary p-2 rounded font-mono">{tradeResult}</p>}</div></DialogContent></Dialog></td></tr>))}</tbody></table></div>
        </TabsContent>
        <TabsContent value="positions">
          <div className="overflow-x-auto"><table className="w-full text-sm"><thead><tr className="border-b border-border text-muted-foreground text-xs"><th className="text-left p-3">Token</th><th className="text-right p-3">Invested</th><th className="text-right p-3">Tokens</th><th className="text-right p-3">Current Price</th><th className="text-right p-3">PnL %</th><th className="text-right p-3">Bought</th><th className="text-center p-3">Action</th></tr></thead>
          <tbody>{positions.length === 0 && (<tr><td colSpan={7} className="text-center p-8 text-muted-foreground">No open positions</td></tr>)}
          {positions.map((p, i) => (<tr key={p.token_address + i} className="border-b border-border/50 hover:bg-secondary/30"><td className="p-3 font-mono text-xs">{p.token_address.slice(0, 8)}...{p.token_address.slice(-4)}</td><td className="text-right p-3 font-mono">{p.amount_sol_invested.toFixed(4)} SOL</td><td className="text-right p-3 font-mono">{p.amount_tokens.toLocaleString()}</td><td className="text-right p-3 font-mono">{p.current_price_usd != null ? `$${p.current_price_usd.toFixed(8)}` : "\u2014"}</td><td className={`text-right p-3 font-mono font-bold ${(p.pnl_pct ?? 0) >= 0 ? "text-green-400" : "text-red-400"}`}>{p.pnl_pct != null ? `${p.pnl_pct > 0 ? "+" : ""}${p.pnl_pct.toFixed(2)}%` : "\u2014"}</td><td className="text-right p-3 text-xs text-muted-foreground">{p.bought_at ? new Date(p.bought_at).toLocaleDateString() : "\u2014"}</td><td className="text-center p-3"><Button size="sm" variant="destructive" onClick={() => handleSell(p.token_address)}>Sell</Button></td></tr>))}</tbody></table></div>
          {tradeResult && <p className="mt-4 text-sm text-muted-foreground bg-secondary p-3 rounded font-mono">{tradeResult}</p>}
        </TabsContent>
        <TabsContent value="history"><Card className="bg-card border-border"><CardHeader><CardTitle className="text-sm">Trade History ({trades.total} trades)</CardTitle></CardHeader><CardContent>{trades.trades.length === 0 ? <p className="text-muted-foreground text-sm">No trades yet</p> : (<div className="space-y-2 max-h-96 overflow-y-auto">{(trades.trades as Array<Record<string, unknown>>).slice().reverse().map((t, i) => (<div key={i} className="flex items-center justify-between p-3 bg-secondary/30 rounded-lg text-xs font-mono"><div className="flex items-center gap-2">{String(t.side).includes("buy") ? <TrendingUp className="h-3 w-3 text-green-400" /> : <TrendingDown className="h-3 w-3 text-red-400" />}<span className={String(t.side).includes("buy") ? "text-green-400" : "text-red-400"}>{String(t.side).toUpperCase()}</span><span className="text-muted-foreground">{String(t.token || "").slice(0, 8)}...</span></div><div className="text-muted-foreground">{String(t.ts || "").slice(0, 19)}</div></div>))}</div>)}</CardContent></Card></TabsContent>
        <TabsContent value="settings">{settings && (<div className="grid grid-cols-1 md:grid-cols-2 gap-4"><Card className="bg-card border-border"><CardHeader><CardTitle className="text-sm flex items-center gap-2"><Zap className="h-4 w-4" /> Auto-Trading</CardTitle></CardHeader><CardContent className="space-y-4"><div className="flex items-center justify-between"><span className="text-sm">Enable Auto-Trade</span><Switch checked={autoTrading} onCheckedChange={toggleAutoTrade} /></div><div><label className="text-xs text-muted-foreground">Take Profit %</label><p className="font-mono text-lg">{settings.take_profit_pct}%</p></div><div><label className="text-xs text-muted-foreground">Stop Loss %</label><p className="font-mono text-lg">{settings.stop_loss_pct}%</p></div></CardContent></Card><Card className="bg-card border-border"><CardHeader><CardTitle className="text-sm flex items-center gap-2"><Shield className="h-4 w-4" /> Risk Management</CardTitle></CardHeader><CardContent className="space-y-4"><div><label className="text-xs text-muted-foreground">Max Trade Size</label><p className="font-mono text-lg">{settings.max_trade_sol} SOL</p></div><div><label className="text-xs text-muted-foreground">Daily Loss Limit</label><p className="font-mono text-lg">{settings.daily_loss_limit_sol} SOL</p></div><div><label className="text-xs text-muted-foreground">Slippage</label><p className="font-mono text-lg">{settings.slippage_bps} bps</p></div></CardContent></Card><Card className="bg-card border-border"><CardHeader><CardTitle className="text-sm flex items-center gap-2"><AlertTriangle className="h-4 w-4" /> Token Filters</CardTitle></CardHeader><CardContent className="space-y-4"><div><label className="text-xs text-muted-foreground">Min Liquidity</label><p className="font-mono text-lg">{fmt(settings.min_liquidity_usd)}</p></div><div><label className="text-xs text-muted-foreground">Min Transactions</label><p className="font-mono text-lg">{settings.min_transactions}</p></div><div><label className="text-xs text-muted-foreground">Market Cap Range</label><p className="font-mono text-lg">{fmt(settings.min_market_cap)} \u2014 {fmt(settings.max_market_cap)}</p></div></CardContent></Card><Card className="bg-card border-border"><CardHeader><CardTitle className="text-sm flex items-center gap-2"><Wallet className="h-4 w-4" /> Wallet</CardTitle></CardHeader><CardContent className="space-y-4">{wallet && (<><div><label className="text-xs text-muted-foreground">Public Key</label><p className="font-mono text-xs break-all">{wallet.public_key}</p></div><div><label className="text-xs text-muted-foreground">Balance</label><p className="font-mono text-lg">{wallet.balance_sol.toFixed(4)} SOL</p></div></>)}</CardContent></Card></div>)}</TabsContent>
      </Tabs>
    </div>
  );
}
