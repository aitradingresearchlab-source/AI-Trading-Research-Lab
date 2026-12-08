# Changelog 0.9.0 → 10.0.0

## Novo: Hyperliquid Live Trading Desk

* **Coletor em tempo real** (`lab desk collector`): WebSocket público da Hyperliquid (`allMids`, `trades`, `l2Book`,
  `candle`, `activeAssetCtx`) + REST `/info`; validação dos ativos no universo de perpétuos; reconexão com recuo
  exponencial e jitter; ping de aplicação com medida de latência; recuperação REST após cada conexão e em assinatura
  nova (em segundo plano, sem travar a leitura); orçamento de peso REST; detecção de dados atrasados; API local só
  de leitura (`127.0.0.1:8765`).
* **Motor de execução simulada** (`lab desk engine`): scanner de sinais das estratégias existentes; instâncias na
  carteira principal (só hipóteses APROVADO validadas na Hyperliquid) ou no sandbox (exploratório); long/short,
  tamanho por alocação e alavancagem, SL/TP/trailing em candles de 1 minuto, taxas, slippage pelo spread, funding
  horário pela taxa liquidada (`fundingHistory`), PnL realizado/não realizado, limites de exposição, kill switch, parada de emergência, suspensão com dados
  velhos ou coletor parado, histórico imutável, capital virtual configurável.
* **Gateway de IA**: modos FREE (padrão), HYBRID e AI RESEARCH; estimativa de custo máximo antes de cada chamada,
  limites rígidos dia/semana/mês (US$ 1/5/20, só reduzíveis pelo dashboard), real × estimado separados, cache.
* **Dashboard**: nova seção "Live Trading Desk" com 10 páginas (Live Trading Desk, Market Radar, Market
  Intelligence, Signal Center, Live Positions, Trade History, Performance Center, AI Agent Activity, API Cost
  Monitor, System Health); visual de terminal escuro (marrom/laranja/cobre), radar neural animado (canvas) com
  estado real de conexão e da IA, gráfico ao vivo com candles/linha, EMA, VWAP, Bollinger, volume, RSI, MACD,
  sinais por classe, entradas/saídas simuladas, preço médio, stop e alvo.
* **CLI** `lab desk ...` e scripts `iniciar_live_desk.bat` / `parar_live_desk.bat`.
* **Banco** `data/desk.db` separado do `lab.db`.

## Alterado

* Página "Market Intelligence" do Research Lab → "Market Data (pesquisa)" (evita confusão com a do desk).
* Navegação do dashboard em duas seções.
* `pyproject.toml`: versão 10.0.0; dependência `websockets` declarada.
* `setup_windows.bat`: mostra os atalhos do desk.

## Sem mudança

* Critérios de validação, protocolo e gates; `lab.db`; programa de 7 dias; rotina diária; paper por hipótese.
* Nenhuma ordem real, chave, carteira ou transferência.

## Documentação

`docs/LIVE_DESK.md`, `docs/LIVE_DESK_API.md`, `docs/LIVE_DESK_OPERACAO.md`, `docs/AUDIT_REPORT_v10.md`,
`docs/TEST_REPORT_v10.md`, `docs/MIGRATION_v10.md`, ADR-057, `MANUAL_WINDOWS.md` atualizado.
