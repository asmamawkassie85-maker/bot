import { NextRequest, NextResponse } from 'next/server';

const SERVICE_ID = 'asme_trading_bot_20db32ea';

async function callBackend(path: string, body?: Record<string, unknown>, method: string = 'POST') {
  const runtimeUri = process.env.CODEWORDS_RUNTIME_URI;
  const apiKey = process.env.CODEWORDS_API_KEY;
  if (!runtimeUri || !apiKey) throw new Error('Missing CODEWORDS env vars');
  const url = `${runtimeUri}/run/${SERVICE_ID}${path}`;
  const options: RequestInit = {
    method,
    headers: { 'Authorization': `Bearer ${apiKey}`, 'Content-Type': 'application/json' },
  };
  if (body && method !== 'GET') options.body = JSON.stringify(body);
  const response = await fetch(url, options);
  if (!response.ok) {
    const errorText = await response.text();
    return NextResponse.json({ error: errorText }, { status: response.status });
  }
  return NextResponse.json(await response.json());
}

export async function POST(req: NextRequest) {
  const { action, ...params } = await req.json();
  switch (action) {
    case 'fetch_tokens': return callBackend('/', params);
    case 'buy': return callBackend('/trade/buy', params);
    case 'sell': return callBackend('/trade/sell', params);
    case 'safety': return callBackend('/safety', params);
    case 'update_settings': return callBackend('/settings', params);
    case 'auto_trade': return callBackend('/auto-trade/execute', params);
    default: return NextResponse.json({ error: 'Unknown action' }, { status: 400 });
  }
}

export async function GET(req: NextRequest) {
  const action = new URL(req.url).searchParams.get('action');
  switch (action) {
    case 'positions': return callBackend('/positions', undefined, 'GET');
    case 'wallet': return callBackend('/wallet', undefined, 'GET');
    case 'settings': return callBackend('/settings', undefined, 'GET');
    case 'trades': return callBackend('/trades', undefined, 'GET');
    default: return NextResponse.json({ error: 'Unknown action' }, { status: 400 });
  }
}
