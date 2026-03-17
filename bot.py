import asyncio
import aiohttp
import sqlite3
import json
import logging
from datetime import datetime, timezone
from typing import Optional

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
log = logging.getLogger(__name__)

DB = 'simulator.db'

# ── Configurações dos filtros (espelham o monitor) ─────────────────────────
CONFIG = {
    'min_liq':       5_000,    # liquidez mínima em USD
    'min_vol':       1_000,    # volume mínimo 24h
    'max_age_h':     24,       # só tokens lançados nas últimas N horas
    'target_pct':    100.0,    # alvo de lucro: +100%
    'stop_loss_pct': -20.0,    # stop loss: -20%
    'max_hold_h':    24,       # tempo máximo de holding em horas
    'track_interval_min': 5,   # intervalo de rastreamento em minutos
    'networks': ['solana'],    # redes monitoradas
}

# ── Banco de dados ──────────────────────────────────────────────────────────
def init_db():
    con = sqlite3.connect(DB)
    con.execute('''
        CREATE TABLE IF NOT EXISTS trades (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            address      TEXT NOT NULL,
            symbol       TEXT,
            name         TEXT,
            network      TEXT,
            dex          TEXT,
            entry_price  REAL NOT NULL,
            entry_time   TEXT NOT NULL,
            entry_liq    REAL,
            entry_vol    REAL,
            entry_mc     REAL,
            status       TEXT DEFAULT 'open',   -- open | closed
            exit_price   REAL,
            exit_time    TEXT,
            exit_reason  TEXT,                  -- target | stop | timeout
            pnl_pct      REAL,
            peak_price   REAL,
            peak_time    TEXT,
            peak_pct     REAL,
            ideal_exit_pct REAL,
            hold_minutes INTEGER,
            snapshots    TEXT DEFAULT '[]'       -- JSON array de price snapshots
        )
    ''')
    con.execute('''
        CREATE TABLE IF NOT EXISTS stats (
            key   TEXT PRIMARY KEY,
            value TEXT
        )
    ''')
    con.commit()
    con.close()
    log.info('DB inicializado')

def get_open_trades():
    con = sqlite3.connect(DB)
    rows = con.execute("SELECT * FROM trades WHERE status='open'").fetchall()
    cols = [d[0] for d in con.execute("SELECT * FROM trades LIMIT 0").description or
            sqlite3.connect(DB).execute("PRAGMA table_info(trades)").fetchall()]
    con.close()
    # retorna lista de dicts
    con2 = sqlite3.connect(DB)
    con2.row_factory = sqlite3.Row
    rows = con2.execute("SELECT * FROM trades WHERE status='open'").fetchall()
    con2.close()
    return [dict(r) for r in rows]

def get_all_trades(limit=200):
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    rows = con.execute("SELECT * FROM trades ORDER BY entry_time DESC LIMIT ?", (limit,)).fetchall()
    con.close()
    return [dict(r) for r in rows]

def open_trade(address, symbol, name, network, dex, price, liq, vol, mc):
    con = sqlite3.connect(DB)
    # evita duplicata — só abre se não há trade aberto para esse endereço
    existing = con.execute(
        "SELECT id FROM trades WHERE address=? AND status='open'", (address,)
    ).fetchone()
    if existing:
        con.close()
        return None
    now = datetime.now(timezone.utc).isoformat()
    cur = con.execute('''
        INSERT INTO trades
        (address,symbol,name,network,dex,entry_price,entry_time,entry_liq,entry_vol,entry_mc,peak_price,peak_time)
        VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
    ''', (address, symbol, name, network, dex, price, now, liq, vol, mc, price, now))
    trade_id = cur.lastrowid
    con.commit()
    con.close()
    log.info(f'📥 COMPRA SIMULADA  {symbol} @ ${price:.8f}  liq=${liq:,.0f}')
    return trade_id

def update_snapshot(trade_id, price, snapshots: list):
    snapshots.append({'t': datetime.now(timezone.utc).isoformat(), 'p': price})
    con = sqlite3.connect(DB)
    con.execute("UPDATE trades SET snapshots=? WHERE id=?", (json.dumps(snapshots), trade_id))
    con.commit()
    con.close()

def close_trade(trade_id, price, reason, peak_price, peak_time, peak_pct, snapshots):
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    trade = dict(con.execute("SELECT * FROM trades WHERE id=?", (trade_id,)).fetchone())
    entry = trade['entry_price']
    pnl = (price - entry) / entry * 100 if entry else 0
    now = datetime.now(timezone.utc).isoformat()

    # calcula ponto ideal: maior pico atingido
    ideal = peak_pct

    # hold em minutos
    from datetime import datetime as dt
    entry_dt = dt.fromisoformat(trade['entry_time'])
    exit_dt  = dt.fromisoformat(now)
    hold_min = int((exit_dt - entry_dt).total_seconds() / 60)

    con.execute('''
        UPDATE trades SET
            status=?, exit_price=?, exit_time=?, exit_reason=?,
            pnl_pct=?, peak_price=?, peak_time=?, peak_pct=?,
            ideal_exit_pct=?, hold_minutes=?, snapshots=?
        WHERE id=?
    ''', ('closed', price, now, reason, round(pnl,2),
          peak_price, peak_time, round(peak_pct,2),
          round(ideal,2), hold_min, json.dumps(snapshots), trade_id))
    con.commit()
    con.close()

    emoji = '✅' if pnl > 0 else '🔴'
    log.info(f'{emoji} FECHADO {reason.upper():8s} {trade["symbol"]} '
             f'entrada=${entry:.8f} saída=${price:.8f} PnL={pnl:+.1f}% '
             f'pico={peak_pct:+.1f}% hold={hold_min}min')

# ── Fetch de preço atual via DexScreener ───────────────────────────────────
async def fetch_price(session: aiohttp.ClientSession, address: str, chain: str) -> Optional[float]:
    try:
        url = f'https://api.dexscreener.com/tokens/v1/{chain}/{address}'
        async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as r:
            if r.status != 200:
                return None
            data = await r.json()
            pairs = data if isinstance(data, list) else data.get('pairs', [])
            if not pairs:
                return None
            # pega o par com maior liquidez
            best = max(pairs, key=lambda p: p.get('liquidity', {}).get('usd', 0))
            return float(best.get('priceUsd', 0)) or None
    except Exception:
        return None

# ── Fetch de novos tokens via DexScreener ──────────────────────────────────
async def fetch_new_tokens(session: aiohttp.ClientSession, network: str):
    chain_map = {
        'solana': 'solana', 'base': 'base',
        'bsc': 'bsc', 'ethereum': 'ethereum', 'tron': 'tron'
    }
    chain = chain_map.get(network, network)
    tokens = []
    seen = set()

    endpoints = [
        f'https://api.dexscreener.com/latest/dex/pairs/{chain}',
        f'https://api.dexscreener.com/token-profiles/latest/v1',
    ]
    if network == 'solana':
        for dex in ['raydium', 'orca', 'meteora', 'pump-fun']:
            endpoints.append(f'https://api.dexscreener.com/latest/dex/pairs/{chain}/{dex}')

    for url in endpoints:
        try:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=15)) as r:
                if r.status != 200:
                    continue
                data = await r.json()
                pairs = data if isinstance(data, list) else data.get('pairs', [])
                for p in pairs:
                    if p.get('chainId') != chain:
                        continue
                    addr = p.get('baseToken', {}).get('address')
                    if not addr or addr in seen:
                        continue
                    seen.add(addr)
                    tokens.append(p)
        except Exception:
            continue

    return tokens

# ── Aplicar filtros (espelham o monitor) ───────────────────────────────────
def passes_filter(pair: dict) -> bool:
    liq = pair.get('liquidity', {}).get('usd', 0) or 0
    vol = pair.get('volume', {}).get('h24', 0) or 0
    created = pair.get('pairCreatedAt')
    price = float(pair.get('priceUsd', 0) or 0)

    if liq < CONFIG['min_liq']:
        return False
    if vol < CONFIG['min_vol']:
        return False
    if not price:
        return False
    if created:
        ms = created if created > 1e12 else created * 1000
        age_h = (datetime.now(timezone.utc).timestamp() * 1000 - ms) / 3_600_000
        if age_h > CONFIG['max_age_h']:
            return False
    return True

# ── Loop principal: detecta novos tokens ───────────────────────────────────
async def scanner_loop(session: aiohttp.ClientSession):
    known = set()
    # carrega endereços já conhecidos do DB
    con = sqlite3.connect(DB)
    for row in con.execute("SELECT address FROM trades"):
        known.add(row[0])
    con.close()

    while True:
        for net in CONFIG['networks']:
            try:
                tokens = await fetch_new_tokens(session, net)
                log.info(f'[{net}] {len(tokens)} tokens encontrados')
                for t in tokens:
                    addr = t.get('baseToken', {}).get('address')
                    if not addr or addr in known:
                        continue
                    if not passes_filter(t):
                        continue
                    known.add(addr)
                    price  = float(t.get('priceUsd', 0) or 0)
                    symbol = t.get('baseToken', {}).get('symbol', '?')
                    name   = t.get('baseToken', {}).get('name', '?')
                    dex    = t.get('dexId', '?')
                    liq    = t.get('liquidity', {}).get('usd', 0) or 0
                    vol    = t.get('volume', {}).get('h24', 0) or 0
                    mc     = t.get('marketCap', 0) or 0
                    open_trade(addr, symbol, name, net, dex, price, liq, vol, mc)
            except Exception as e:
                log.error(f'Scanner error [{net}]: {e}')

        await asyncio.sleep(30)  # escaneia a cada 30s

# ── Loop de rastreamento: atualiza preços dos trades abertos ───────────────
async def tracker_loop(session: aiohttp.ClientSession):
    chain_map = {'solana':'solana','base':'base','bsc':'bsc','ethereum':'ethereum','tron':'tron'}

    while True:
        trades = get_open_trades()
        if trades:
            log.info(f'Rastreando {len(trades)} trades abertos...')

        for trade in trades:
            addr    = trade['address']
            chain   = chain_map.get(trade['network'], 'solana')
            entry   = trade['entry_price']
            peak_p  = trade['peak_price'] or entry
            peak_t  = trade['peak_time'] or trade['entry_time']
            snaps   = json.loads(trade['snapshots'] or '[]')

            price = await fetch_price(session, addr, chain)
            if not price:
                continue

            # atualiza pico
            if price > peak_p:
                peak_p = price
                peak_t = datetime.now(timezone.utc).isoformat()
            peak_pct = (peak_p - entry) / entry * 100 if entry else 0

            update_snapshot(trade['id'], price, snaps)

            pnl = (price - entry) / entry * 100 if entry else 0

            # verifica condições de saída
            from datetime import datetime as dt
            entry_dt = dt.fromisoformat(trade['entry_time'])
            hold_h   = (datetime.now(timezone.utc) - entry_dt.replace(tzinfo=timezone.utc)).total_seconds() / 3600

            reason = None
            if pnl >= CONFIG['target_pct']:
                reason = 'target'
            elif pnl <= CONFIG['stop_loss_pct']:
                reason = 'stop'
            elif hold_h >= CONFIG['max_hold_h']:
                reason = 'timeout'

            if reason:
                close_trade(trade['id'], price, reason, peak_p, peak_t, peak_pct, snaps)
            else:
                # só atualiza pico no DB
                con = sqlite3.connect(DB)
                con.execute(
                    "UPDATE trades SET peak_price=?,peak_time=?,peak_pct=? WHERE id=?",
                    (peak_p, peak_t, round(peak_pct,2), trade['id'])
                )
                con.commit()
                con.close()

            await asyncio.sleep(1)  # throttle entre requests

        interval = CONFIG['track_interval_min'] * 60
        await asyncio.sleep(interval)

# ── Entry point ────────────────────────────────────────────────────────────
async def main():
    init_db()
    connector = aiohttp.TCPConnector(limit=20)
    async with aiohttp.ClientSession(connector=connector) as session:
        await asyncio.gather(
            scanner_loop(session),
            tracker_loop(session),
        )

if __name__ == '__main__':
    asyncio.run(main())
