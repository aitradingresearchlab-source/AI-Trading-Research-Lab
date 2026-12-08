# Live Trading Desk: documentação de APIs (v10.0)

## 1. Fontes consultadas e limitações

* O site de documentação da Hyperliquid (`hyperliquid.gitbook.io`) **não resolveu** a partir do ambiente de
  desenvolvimento (erro de DNS). Os formatos abaixo foram conferidos (a) no SDK oficial `hyperliquid-python-sdk`
  0.24.1 (PyPI; só leitura do código, não é dependência do projeto) e (b) em chamadas reais feitas durante o
  desenvolvimento (2026-12-07). Mudanças futuras da API podem exigir ajuste dos parsers (`desk/hl.py`).
* Só endpoints **públicos, de leitura**. Nenhuma chave, endereço de carteira ou assinatura. O endpoint `/exchange`
  (ordens) não é usado e um teste estático impede sua introdução.

## 2. Hyperliquid: endpoints usados

### WebSocket `wss://api.hyperliquid.xyz/ws`

Assinatura: `{"method": "subscribe", "subscription": {...}}`. Ping de aplicação: `{"method": "ping"}` → resposta
`{"channel": "pong"}` (o SDK oficial envia a cada 50 s; o desk, a cada `ping_seconds` = 30 s, e mede o RTT).

| Assinatura | Mensagem (`channel`, `data`) | Uso |
|---|---|---|
| `{"type": "allMids"}` | `allMids`, `{"mids": {coin: "px"}}` | preço mid |
| `{"type": "trades", "coin": C}` | `trades`, lista de `{coin, side: "B"/"A", px, sz, time, hash, tid, users}` | fluxo e negócios grandes |
| `{"type": "l2Book", "coin": C}` | `l2Book`, `{coin, time, levels: [[{px, sz, n}...], [...]]}` (20 níveis por lado) | spread, desequilíbrio |
| `{"type": "candle", "coin": C, "interval": I}` | `candle`, `{t, T, s, i, o, c, h, l, v, n}` | gráfico, sinais |
| `{"type": "activeAssetCtx", "coin": C}` | `activeAssetCtx`, `{coin, ctx: {funding, openInterest, prevDayPx, dayNtlVlm, premium, oraclePx, markPx, midPx, impactPxs, dayBaseVlm}}` | mark, oracle, funding, OI, volume |

Assinaturas por ativo: 3 + intervalos padrão (1m, 15m) + pares extras (gráfico em foco e instâncias simuladas).
Com 10 ativos: 51 a 54 assinaturas; teto local `max_subscriptions` = 200.

### REST `POST https://api.hyperliquid.xyz/info`

| Corpo | Resposta | Peso usado no orçamento local |
|---|---|---|
| `{"type": "metaAndAssetCtxs"}` | `[{"universe": [{name, szDecimals, maxLeverage, isDelisted?}]}, [ctx...]]` | 20 |
| `{"type": "candleSnapshot", "req": {coin, interval, startTime, endTime}}` | lista de candles | 20 + ⌈n/60⌉ |
| `{"type": "l2Book", "coin": C}` | livro | 20 |
| `{"type": "fundingHistory", "coin": C, "startTime": ms}` | `[{coin, fundingRate, premium, time}]` (1 por hora) | 45 |

Orçamento: 800 de peso por minuto (`rest_weight_per_minute`), abaixo do limite publicado de 1200/min por IP. Ao
atingir o teto o cliente espera (verificado em produção: o peso chegou a 800 e as chamadas foram adiadas, sem erro).

### Liquidações

Não há fluxo público de liquidações do mercado inteiro. Eventos de liquidação aparecem só em canais de usuário
(`userEvents`, `userFills`, que exigem endereço) e os negócios públicos não marcam liquidação. O desk mostra
**N/A** com essa explicação e não estima liquidações a partir de open interest.

## 3. API local do desk (somente leitura)

Servidor HTTP do coletor em `127.0.0.1:8765` (`[desk].api_port`), só na máquina local, só `GET`:

| Rota | Resposta |
|---|---|
| `GET /api/radar` | `{"ok": true, "now_ms": ..., "market": [...], "connection": {...}, "ai": {...}, "portfolios": {...}, "exposure": {...}, "control": {...}}`: o mesmo estado que o dashboard lê do banco; alimenta o radar neural |
| `GET /api/health` | `{"ok": true, "now_ms": ...}` |

Qualquer outra rota: 404. `POST`/`PUT`/`DELETE`: rejeitados (501). Não há rota que execute ação.

## 4. CLI (`lab desk ...`)

| Comando | Efeito |
|---|---|
| `lab desk start` / `stop` / `status` | inicia, para ou mostra os serviços (coletor e motor) e os controles |
| `lab desk collector` / `engine` | roda um serviço em primeiro plano (depuração) |
| `lab desk set scanner on\|off` | Market Scanner (coleta e scanner de sinais) |
| `lab desk set paper on\|off` | paper trading do desk (entradas simuladas) |
| `lab desk set pause on\|off` | pausa o motor (mantém proteções de saída) |
| `lab desk set ai on\|off` e `set ai-mode FREE\|HYBRID\|AI_RESEARCH` | IA (nada pago em FREE) |
| `lab desk emergency-stop --reason …` | parada de emergência |
| `lab desk reset-emergency --reason …` / `reset-kill-switch --reason …` | reset humano com motivo registrado |
| `lab desk watchlist list\|add C\|remove C` | lista de ativos |
| `lab desk add sandbox\|principal ESTRATÉGIA ATIVO [--interval --hypothesis --allocation --sl --tp --trail]` | instância simulada (principal só com hipótese elegível) |

## 5. Banco `data/desk.db`

| Grupo | Tabelas |
|---|---|
| Controle | `desk_meta`, `desk_kv` (sinalizadores), `desk_services` (PID, pulso), `desk_events` (log) |
| Mercado | `mkt_assets`, `mkt_ctx`, `mkt_ctx_hist`, `mkt_mids`, `mkt_book`, `mkt_trades` (24 h), `mkt_candles`, `mkt_funding`, `conn_metrics` |
| Simulação | `sim_instances`, `sim_signals`, `sim_positions`, `sim_fills`, `sim_funding`, `sim_equity` |
| IA | `ai_ledger` (estimado e real separados), `ai_cache` |

Gatilhos impedem apagar ou alterar execuções, sinais, funding e posições encerradas; no `ai_ledger` nada é apagado e
estimativa e custo real já gravados não mudam (só status e custo real ainda vazio são preenchidos).

## 6. Claude (opcional, pago)

Só nos modos HYBRID e AI RESEARCH, com IA ligada e dentro dos limites. Chamada:
`claude -p <prompt> --model <[desk.ai].model> --max-budget-usd <estimativa> --output-format json --tools "" --strict-mcp-config --no-session-persistence`,
com diretório de trabalho `data/ai_desk` (sem CLAUDE.md, hooks ou MCP do laboratório). O custo real vem de
`total_cost_usd` da resposta. Testes nunca chamam o Claude real (`LAB_FORBID_REAL_AI`).
