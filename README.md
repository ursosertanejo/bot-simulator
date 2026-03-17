# Bot Simulator — Paper Trading

Simula compras de tokens que passam pelos filtros do monitor e rastreia onde seria o ponto ideal de saída.

## Como funciona

1. **Scanner** — a cada 30s busca novos tokens na DexScreener
2. **Filtros** — aplica os mesmos critérios do monitor (liquidez, volume, idade)
3. **Entrada simulada** — registra preço de entrada quando token passa nos filtros
4. **Rastreamento** — atualiza preço a cada 5 minutos e registra o pico máximo
5. **Saída automática** por 3 critérios:
   - ✅ **Alvo**: +100% de lucro
   - 🔴 **Stop loss**: -20%
   - ⏱ **Timeout**: 24 horas sem atingir alvo

## Dashboard

Acesse `http://localhost:8080` para ver:
- Win rate e PnL médio
- Gráfico de PnL acumulado
- Análise do ponto ideal de saída por operação
- Histórico completo de todas as operações

## Configuração (bot.py)

```python
CONFIG = {
    'min_liq':       5_000,    # liquidez mínima USD
    'min_vol':       1_000,    # volume mínimo 24h
    'max_age_h':     24,       # só tokens lançados nas últimas N horas
    'target_pct':    100.0,    # alvo de lucro %
    'stop_loss_pct': -20.0,    # stop loss %
    'max_hold_h':    24,       # tempo máximo de holding
    'track_interval_min': 5,   # intervalo de rastreamento
    'networks': ['solana'],    # redes: solana, base, bsc, ethereum, tron
}
```

## Deploy no Railway

1. Crie um novo projeto em [railway.app](https://railway.app)
2. Conecte este repositório do GitHub
3. O Railway detecta o `Procfile` automaticamente
4. Acesse a URL gerada para ver o dashboard

## Rodar localmente

```bash
pip install -r requirements.txt
python main.py
```
