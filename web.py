from flask import Flask, jsonify, render_template_string
import sqlite3
import json
from datetime import datetime, timezone

app = Flask(__name__)
DB = 'simulator.db'

def query(sql, params=()):
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    rows = con.execute(sql, params).fetchall()
    con.close()
    return [dict(r) for r in rows]

@app.route('/api/trades')
def api_trades():
    trades = query("SELECT * FROM trades ORDER BY entry_time DESC LIMIT 500")
    return jsonify(trades)

@app.route('/api/stats')
def api_stats():
    all_closed = query("SELECT * FROM trades WHERE status='closed'")
    open_trades = query("SELECT * FROM trades WHERE status='open'")

    total = len(all_closed)
    if total == 0:
        return jsonify({
            'total': 0, 'open': len(open_trades),
            'wins': 0, 'losses': 0, 'win_rate': 0,
            'avg_pnl': 0, 'avg_hold_min': 0,
            'best_trade': None, 'worst_trade': None,
            'avg_peak': 0, 'by_reason': {},
            'pnl_series': []
        })

    wins   = [t for t in all_closed if (t['pnl_pct'] or 0) > 0]
    losses = [t for t in all_closed if (t['pnl_pct'] or 0) <= 0]
    avg_pnl  = sum(t['pnl_pct'] or 0 for t in all_closed) / total
    avg_hold = sum(t['hold_minutes'] or 0 for t in all_closed) / total
    avg_peak = sum(t['peak_pct'] or 0 for t in all_closed) / total

    best  = max(all_closed, key=lambda t: t['pnl_pct'] or 0)
    worst = min(all_closed, key=lambda t: t['pnl_pct'] or 0)

    by_reason = {}
    for t in all_closed:
        r = t['exit_reason'] or 'unknown'
        if r not in by_reason:
            by_reason[r] = {'count': 0, 'avg_pnl': 0, 'total_pnl': 0}
        by_reason[r]['count'] += 1
        by_reason[r]['total_pnl'] += t['pnl_pct'] or 0
    for r in by_reason:
        by_reason[r]['avg_pnl'] = round(by_reason[r]['total_pnl'] / by_reason[r]['count'], 2)

    # série temporal de PnL acumulado
    sorted_trades = sorted(all_closed, key=lambda t: t['exit_time'] or '')
    cum = 0
    pnl_series = []
    for t in sorted_trades:
        cum += t['pnl_pct'] or 0
        pnl_series.append({'t': t['exit_time'], 'cum': round(cum, 2), 'pnl': t['pnl_pct']})

    return jsonify({
        'total': total,
        'open': len(open_trades),
        'wins': len(wins),
        'losses': len(losses),
        'win_rate': round(len(wins) / total * 100, 1),
        'avg_pnl': round(avg_pnl, 2),
        'avg_hold_min': round(avg_hold, 1),
        'avg_peak': round(avg_peak, 2),
        'best_trade': best,
        'worst_trade': worst,
        'by_reason': by_reason,
        'pnl_series': pnl_series
    })

@app.route('/api/trade/<int:trade_id>')
def api_trade_detail(trade_id):
    rows = query("SELECT * FROM trades WHERE id=?", (trade_id,))
    if not rows:
        return jsonify({'error': 'not found'}), 404
    t = rows[0]
    t['snapshots'] = json.loads(t['snapshots'] or '[]')
    return jsonify(t)

DASHBOARD_HTML = '''<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Bot Simulator — Dashboard</title>
<link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;600;700;800&family=IBM+Plex+Mono:wght@400;600&display=swap" rel="stylesheet">
<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.0/chart.umd.min.js"></script>
<style>
*{box-sizing:border-box;margin:0;padding:0}
:root{
  --bg:#13131a;--bg2:#1a1a24;--bg3:#22222e;--bg4:#2a2a38;
  --text:#e8e8f0;--muted:#6b6b80;--muted2:#44445a;
  --border:rgba(255,255,255,0.07);--border2:rgba(255,255,255,0.12);
  --green:#10b981;--green-bg:rgba(16,185,129,0.1);
  --red:#ef4444;--red-bg:rgba(239,68,68,0.1);
  --amber:#f59e0b;--amber-bg:rgba(245,158,11,0.1);
  --blue:#3b82f6;--blue-bg:rgba(59,130,246,0.1);
  --font:'Plus Jakarta Sans',sans-serif;--mono:'IBM Plex Mono',monospace;
}
body{background:var(--bg);color:var(--text);font-family:var(--font);font-size:14px;min-height:100vh}
.header{background:var(--bg2);border-bottom:1px solid var(--border2);padding:14px 24px;display:flex;align-items:center;gap:12px;position:sticky;top:0;z-index:100}
.logo{font-size:18px;font-weight:800;display:flex;align-items:center;gap:8px}
.logo-dot{width:10px;height:10px;border-radius:50%;background:var(--green);box-shadow:0 0 10px var(--green);animation:pulse 2s infinite}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.4}}
.badge{font-size:11px;font-weight:700;padding:3px 10px;border-radius:20px;background:var(--green-bg);color:var(--green);border:1px solid rgba(16,185,129,.25)}
.badge.red{background:var(--red-bg);color:var(--red);border-color:rgba(239,68,68,.25)}
.badge.amber{background:var(--amber-bg);color:var(--amber);border-color:rgba(245,158,11,.25)}
.hright{margin-left:auto;display:flex;gap:8px;align-items:center;font-size:12px;color:var(--muted)}
.main{padding:20px 24px;display:flex;flex-direction:column;gap:20px}
.stats-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px}
.stat-card{background:var(--bg2);border:1px solid var(--border);border-radius:10px;padding:14px 16px}
.stat-label{font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:.08em;color:var(--muted);margin-bottom:6px}
.stat-val{font-size:22px;font-weight:800;font-family:var(--mono)}
.stat-val.green{color:var(--green)}.stat-val.red{color:var(--red)}.stat-val.amber{color:var(--amber)}.stat-val.blue{color:var(--blue)}
.section{background:var(--bg2);border:1px solid var(--border);border-radius:10px;overflow:hidden}
.section-header{padding:14px 18px;border-bottom:1px solid var(--border);font-weight:700;font-size:13px;display:flex;align-items:center;gap:8px}
.charts-row{display:grid;grid-template-columns:1fr 1fr;gap:20px}
@media(max-width:768px){.charts-row{grid-template-columns:1fr}}
.chart-wrap{padding:16px}
canvas{max-height:220px}
table{width:100%;border-collapse:collapse}
thead th{padding:10px 14px;font-size:10px;text-transform:uppercase;letter-spacing:.08em;color:var(--muted);text-align:left;border-bottom:1px solid var(--border2);font-weight:700;background:var(--bg3)}
tbody tr{border-bottom:1px solid var(--border);transition:background .1s;cursor:pointer}
tbody tr:hover{background:var(--bg3)}
td{padding:10px 14px;font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:180px}
.pill{font-size:10px;font-weight:700;padding:2px 8px;border-radius:20px;display:inline-block}
.pill.open{background:var(--blue-bg);color:var(--blue);border:1px solid rgba(59,130,246,.3)}
.pill.target{background:var(--green-bg);color:var(--green);border:1px solid rgba(16,185,129,.3)}
.pill.stop{background:var(--red-bg);color:var(--red);border:1px solid rgba(239,68,68,.3)}
.pill.timeout{background:var(--amber-bg);color:var(--amber);border:1px solid rgba(245,158,11,.3)}
.pos{color:var(--green)}.neg{color:var(--red)}.neu{color:var(--muted)}
.mono{font-family:var(--mono)}

/* Modal */
.modal-bg{display:none;position:fixed;inset:0;background:rgba(0,0,0,.6);z-index:999;align-items:center;justify-content:center}
.modal-bg.open{display:flex}
.modal{background:var(--bg2);border:1px solid var(--border2);border-radius:14px;padding:24px;width:90%;max-width:620px;max-height:85vh;overflow-y:auto}
.modal-title{font-size:16px;font-weight:800;margin-bottom:16px;display:flex;justify-content:space-between;align-items:center}
.modal-close{cursor:pointer;color:var(--muted);font-size:20px;line-height:1}
.detail-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:16px}
.detail-item{background:var(--bg3);border-radius:8px;padding:10px 12px}
.detail-label{font-size:10px;color:var(--muted);font-weight:700;text-transform:uppercase;margin-bottom:3px}
.detail-val{font-size:14px;font-weight:700;font-family:var(--mono)}
.ideal-box{background:rgba(16,185,129,.08);border:1px solid rgba(16,185,129,.2);border-radius:8px;padding:12px 14px;margin-bottom:16px}
.ideal-title{font-size:11px;font-weight:700;color:var(--green);margin-bottom:4px;text-transform:uppercase;letter-spacing:.06em}
.ideal-desc{font-size:13px;color:var(--text);line-height:1.5}
</style>
</head>
<body>
<div class="header">
  <div class="logo"><div class="logo-dot"></div>Bot Simulator</div>
  <span class="badge" id="status-badge">Carregando...</span>
  <div class="hright">
    <span id="last-update">—</span>
    <span>·</span>
    <span id="open-count">0 abertos</span>
  </div>
</div>

<div class="main">
  <div class="stats-grid" id="stats-grid">
    <div class="stat-card"><div class="stat-label">Total operações</div><div class="stat-val mono" id="s-total">—</div></div>
    <div class="stat-card"><div class="stat-label">Win rate</div><div class="stat-val green" id="s-winrate">—</div></div>
    <div class="stat-card"><div class="stat-label">PnL médio</div><div class="stat-val" id="s-avgpnl">—</div></div>
    <div class="stat-card"><div class="stat-label">Pico médio</div><div class="stat-val amber" id="s-avgpeak">—</div></div>
    <div class="stat-card"><div class="stat-label">Hold médio</div><div class="stat-val blue" id="s-avghold">—</div></div>
    <div class="stat-card"><div class="stat-label">Melhor trade</div><div class="stat-val green" id="s-best">—</div></div>
    <div class="stat-card"><div class="stat-label">Pior trade</div><div class="stat-val red" id="s-worst">—</div></div>
    <div class="stat-card"><div class="stat-label">Abertas agora</div><div class="stat-val blue" id="s-open">—</div></div>
  </div>

  <div class="charts-row">
    <div class="section">
      <div class="section-header">📈 PnL Acumulado</div>
      <div class="chart-wrap"><canvas id="chart-pnl"></canvas></div>
    </div>
    <div class="section">
      <div class="section-header">🎯 Saídas por motivo</div>
      <div class="chart-wrap"><canvas id="chart-reasons"></canvas></div>
    </div>
  </div>

  <div class="section">
    <div class="section-header">📋 Operações <span id="trade-count" style="color:var(--muted);font-weight:400;font-size:12px"></span></div>
    <div style="overflow-x:auto">
    <table>
      <thead>
        <tr>
          <th>Token</th><th>Rede</th><th>Entrada</th><th>Saída</th>
          <th>PnL</th><th>Pico</th><th>Hold</th><th>Status</th>
        </tr>
      </thead>
      <tbody id="trades-body"></tbody>
    </table>
    </div>
  </div>
</div>

<!-- Modal de detalhe -->
<div class="modal-bg" id="modal-bg" onclick="closeModal(event)">
  <div class="modal" id="modal">
    <div class="modal-title">
      <span id="modal-title">Detalhe</span>
      <span class="modal-close" onclick="document.getElementById('modal-bg').classList.remove('open')">✕</span>
    </div>
    <div class="ideal-box" id="ideal-box"></div>
    <div class="detail-grid" id="detail-grid"></div>
    <div class="chart-wrap" style="padding:0"><canvas id="chart-price" style="max-height:180px"></canvas></div>
  </div>
</div>

<script>
let pnlChart=null, reasonChart=null, priceChart=null;

function fmt(n,d=2){
  if(n==null||isNaN(n))return'—';
  const a=Math.abs(n);
  if(a>=1e9)return'$'+(n/1e9).toFixed(d)+'B';
  if(a>=1e6)return'$'+(n/1e6).toFixed(d)+'M';
  if(a>=1e3)return'$'+(n/1e3).toFixed(d)+'K';
  return'$'+n.toFixed(d);
}
function fmtP(p){
  if(!p)return'—';
  if(p<0.000001)return'$'+p.toExponential(2);
  if(p<0.001)return'$'+p.toFixed(7);
  if(p<0.01)return'$'+p.toFixed(6);
  if(p<1)return'$'+p.toFixed(4);
  return'$'+p.toFixed(3);
}
function fmtPct(v){
  if(v==null)return'—';
  const s=v>=0?'+':'';
  return s+v.toFixed(1)+'%';
}
function fmtTime(iso){
  if(!iso)return'—';
  const d=new Date(iso);
  return d.toLocaleString('pt-BR',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'});
}
function fmtHold(min){
  if(!min)return'—';
  if(min<60)return min+'min';
  return Math.floor(min/60)+'h '+(min%60)+'m';
}

async function loadStats(){
  const res=await fetch('/api/stats');
  const s=await res.json();

  document.getElementById('s-total').textContent=s.total;
  document.getElementById('s-winrate').textContent=s.win_rate+'%';
  const avgEl=document.getElementById('s-avgpnl');
  avgEl.textContent=fmtPct(s.avg_pnl);
  avgEl.className='stat-val '+(s.avg_pnl>=0?'green':'red');
  document.getElementById('s-avgpeak').textContent=fmtPct(s.avg_peak);
  document.getElementById('s-avghold').textContent=fmtHold(s.avg_hold_min);
  document.getElementById('s-best').textContent=s.best_trade?fmtPct(s.best_trade.pnl_pct):'—';
  document.getElementById('s-worst').textContent=s.worst_trade?fmtPct(s.worst_trade.pnl_pct):'—';
  document.getElementById('s-open').textContent=s.open;
  document.getElementById('open-count').textContent=s.open+' abertos';

  const badge=document.getElementById('status-badge');
  badge.textContent=s.open>0?'Rodando':'Aguardando tokens';
  badge.className='badge'+(s.open>0?'':' amber');

  // PnL chart
  if(s.pnl_series.length>0){
    const labels=s.pnl_series.map(p=>fmtTime(p.t));
    const data=s.pnl_series.map(p=>p.cum);
    const ctx=document.getElementById('chart-pnl').getContext('2d');
    if(pnlChart)pnlChart.destroy();
    pnlChart=new Chart(ctx,{
      type:'line',
      data:{labels,datasets:[{
        label:'PnL Acumulado %',data,
        borderColor:'#10b981',backgroundColor:'rgba(16,185,129,.08)',
        fill:true,tension:.3,pointRadius:2,borderWidth:2
      }]},
      options:{plugins:{legend:{display:false}},scales:{
        x:{ticks:{color:'#6b6b80',maxTicksLimit:6},grid:{color:'rgba(255,255,255,0.04)'}},
        y:{ticks:{color:'#6b6b80',callback:v=>v+'%'},grid:{color:'rgba(255,255,255,0.04)'}}
      }}
    });
  }

  // Reasons chart
  const reasons=s.by_reason;
  if(Object.keys(reasons).length>0){
    const rLabels={'target':'Alvo ✅','stop':'Stop 🔴','timeout':'Timeout ⏱','unknown':'Outro'};
    const rColors={'target':'#10b981','stop':'#ef4444','timeout':'#f59e0b','unknown':'#6b6b80'};
    const keys=Object.keys(reasons);
    const ctx2=document.getElementById('chart-reasons').getContext('2d');
    if(reasonChart)reasonChart.destroy();
    reasonChart=new Chart(ctx2,{
      type:'doughnut',
      data:{
        labels:keys.map(k=>rLabels[k]||k),
        datasets:[{data:keys.map(k=>reasons[k].count),
          backgroundColor:keys.map(k=>rColors[k]||'#6b6b80'),
          borderWidth:0}]
      },
      options:{plugins:{legend:{labels:{color:'#e8e8f0',font:{size:12}}}}}
    });
  }
}

async function loadTrades(){
  const res=await fetch('/api/trades');
  const trades=await res.json();
  document.getElementById('trade-count').textContent='('+trades.length+')';
  const tbody=document.getElementById('trades-body');
  tbody.innerHTML=trades.map(t=>{
    const pnl=t.pnl_pct;
    const pnlCls=t.status==='open'?'neu':pnl>=0?'pos':'neg';
    const pnlTxt=t.status==='open'?'aberto':fmtPct(pnl);
    const peakTxt=t.peak_pct!=null?fmtPct(t.peak_pct):'—';
    return`<tr onclick="openDetail(${t.id})">
      <td><b>${t.symbol||'?'}</b> <span style="color:var(--muted);font-size:11px">${(t.name||'').slice(0,18)}</span></td>
      <td style="color:var(--muted)">${t.network||'?'}</td>
      <td class="mono">${fmtP(t.entry_price)}</td>
      <td class="mono">${t.exit_price?fmtP(t.exit_price):'—'}</td>
      <td class="${pnlCls} mono">${pnlTxt}</td>
      <td class="amber mono">${peakTxt}</td>
      <td style="color:var(--muted)">${fmtHold(t.hold_minutes)}</td>
      <td><span class="pill ${t.status==='open'?'open':t.exit_reason||''}">${t.status==='open'?'ABERTO':(t.exit_reason||'?').toUpperCase()}</span></td>
    </tr>`;
  }).join('');
}

async function openDetail(id){
  const res=await fetch('/api/trade/'+id);
  const t=await res.json();
  document.getElementById('modal-title').textContent=`${t.symbol} — ${t.name||''}`;

  // Caixa de análise ideal
  const ideal=document.getElementById('ideal-box');
  if(t.status==='closed'&&t.peak_pct!=null){
    const held=fmtHold(t.hold_minutes);
    const saiu=fmtPct(t.pnl_pct);
    const pico=fmtPct(t.peak_pct);
    let advice='';
    if(t.exit_reason==='target') advice=`Alvo atingido em ${held}. O pico foi ${pico} — saída no momento certo.`;
    else if(t.exit_reason==='stop') advice=`Stop ativado em ${held} com ${saiu}. O pico chegou a ${pico} antes da queda.`;
    else if(t.exit_reason==='timeout') advice=`Timeout após ${held}. O pico de ${pico} ocorreu antes — a saída ideal seria antes do timeout.`;
    ideal.innerHTML=`<div class="ideal-title">📊 Análise de saída ideal</div><div class="ideal-desc">${advice} Pico máximo: <b style="color:var(--green)">${pico}</b> — saída real: <b>${saiu}</b>.</div>`;
  } else {
    ideal.innerHTML=`<div class="ideal-title">⏳ Trade aberto</div><div class="ideal-desc">Monitorando em tempo real. Pico atual: <b style="color:var(--amber)">${fmtPct(t.peak_pct)}</b>.</div>`;
  }

  // Grid de detalhes
  const grid=document.getElementById('detail-grid');
  const rows=[
    ['Entrada',fmtP(t.entry_price)],['Saída',t.exit_price?fmtP(t.exit_price):'aberto'],
    ['PnL',fmtPct(t.pnl_pct)],['Pico',fmtPct(t.peak_pct)],
    ['Hold',fmtHold(t.hold_minutes)],['Motivo',(t.exit_reason||'aberto').toUpperCase()],
    ['Liquidez',fmt(t.entry_liq)],['Volume',fmt(t.entry_vol)],
    ['Entrada em',fmtTime(t.entry_time)],['Saída em',fmtTime(t.exit_time)],
  ];
  grid.innerHTML=rows.map(([l,v])=>`
    <div class="detail-item"><div class="detail-label">${l}</div><div class="detail-val">${v}</div></div>
  `).join('');

  // Gráfico de preço
  const snaps=t.snapshots||[];
  if(snaps.length>1){
    const labels=snaps.map(s=>fmtTime(s.t));
    const prices=snaps.map(s=>s.p);
    const entry=t.entry_price;
    const ctx=document.getElementById('chart-price').getContext('2d');
    if(priceChart)priceChart.destroy();
    priceChart=new Chart(ctx,{
      type:'line',
      data:{labels,datasets:[
        {label:'Preço',data:prices,borderColor:'#3b82f6',backgroundColor:'rgba(59,130,246,.08)',fill:true,tension:.3,pointRadius:1,borderWidth:2},
        {label:'Entrada',data:snaps.map(()=>entry),borderColor:'rgba(16,185,129,.5)',borderDash:[4,4],pointRadius:0,borderWidth:1,fill:false},
      ]},
      options:{plugins:{legend:{labels:{color:'#e8e8f0',font:{size:11}}}},scales:{
        x:{ticks:{color:'#6b6b80',maxTicksLimit:5},grid:{color:'rgba(255,255,255,0.04)'}},
        y:{ticks:{color:'#6b6b80'},grid:{color:'rgba(255,255,255,0.04)'}}
      }}
    });
  }

  document.getElementById('modal-bg').classList.add('open');
}

function closeModal(e){
  if(e.target.id==='modal-bg') document.getElementById('modal-bg').classList.remove('open');
}

async function refresh(){
  await Promise.all([loadStats(),loadTrades()]);
  document.getElementById('last-update').textContent='Atualizado '+new Date().toLocaleTimeString('pt-BR');
}

refresh();
setInterval(refresh,30000);
</script>
</body>
</html>'''

@app.route('/')
def dashboard():
    return render_template_string(DASHBOARD_HTML)

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=8080, debug=False)
