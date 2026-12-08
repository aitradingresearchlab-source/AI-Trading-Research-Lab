"""Catálogo pré-registrado do programa de 7 dias: famílias por dia, grades por timeframe e fundamentos.

Escrito antes de qualquer resultado do programa. As grades são definidas em BARRAS por timeframe, com
horizontes equivalentes em tempo (ex.: 1 dia = 96 barras de 15m, 24 de 1h, 6 de 4h). Valores fora dos limites
do `ParamSpec` da estratégia são descartados pelo gerador, nunca ajustados. Nada aqui depende de resultados:
a ordem dos candidatos é decidida pela memória (o que já foi testado), não por desempenho.
"""

from __future__ import annotations

DAYS: dict[int, dict] = {
    1: {"family": "Trend Following e Momentum",
        "items": [("ema_crossover", "long_short", "trend"), ("trend_following", "long_short", "trend"),
                  ("macd_momentum", "long_short", "trend")]},
    2: {"family": "Mean Reversion",
        "items": [("rsi_mean_reversion", "long_short", "base"), ("bollinger_bands", "long_short", "base"),
                  ("rsi_mean_reversion", "long_only", "base"), ("bollinger_bands", "long_only", "base")]},
    3: {"family": "Volatility Breakout",
        "items": [("donchian_breakout", "long_short", "base"), ("donchian_breakout", "long_only", "base")]},
    4: {"family": "Funding Rates e desequilíbrios de mercado",
        "items": [("funding_rate", "long_short", "base"), ("funding_rate", "long_only", "base"),
                  ("funding_rate", "short_only", "base")]},
    5: {"family": "Volume e microestrutura",
        "items": [("volume_breakout", "long_short", "base"), ("volume_breakout", "long_only", "base")]},
    6: {"family": "Regimes de mercado",
        "items": [("trend_following", "long_only", "regime"), ("ema_crossover", "long_only", "regime"),
                  ("trend_following", "short_only", "regime"), ("ema_crossover", "short_only", "regime")]},
    7: {"family": "Correlação, robustez e consolidação", "items": []},
}

# grades por estratégia, variante e timeframe (barras)
GRIDS: dict[tuple[str, str], dict[str, dict[str, list]]] = {
    ("ema_crossover", "trend"): {
        "15m": {"fast": [16, 32, 48, 96], "slow": [192, 288, 384, 480]},
        "1h": {"fast": [6, 12, 24, 48], "slow": [72, 120, 168, 240]},
        "4h": {"fast": [3, 6, 12, 18], "slow": [30, 42, 60, 90]},
        "1d": {"fast": [5, 10, 20], "slow": [50, 100, 200]}},
    ("ema_crossover", "regime"): {
        "15m": {"fast": [96, 192], "slow": [384, 480]},
        "1h": {"fast": [24, 48, 72], "slow": [240, 360, 480]},
        "4h": {"fast": [12, 18, 30], "slow": [120, 180, 300]},
        "1d": {"fast": [20, 50], "slow": [100, 200]}},
    ("trend_following", "trend"): {
        "15m": {"lookback": [96, 192, 384], "trend": [384, 672, 960], "threshold": [0.0, 0.01]},
        "1h": {"lookback": [24, 72, 168], "trend": [168, 336, 720], "threshold": [0.0, 0.02]},
        "4h": {"lookback": [6, 18, 42], "trend": [42, 84, 180], "threshold": [0.0, 0.03]},
        "1d": {"lookback": [20, 50, 100], "trend": [100, 200], "threshold": [0.0, 0.05]}},
    ("trend_following", "regime"): {
        "15m": {"lookback": [192, 384], "trend": [672, 960], "threshold": [0.0, 0.02]},
        "1h": {"lookback": [72, 168, 336], "trend": [480, 720, 960], "threshold": [0.0, 0.02]},
        "4h": {"lookback": [42, 84, 180], "trend": [180, 360, 540], "threshold": [0.0, 0.03]},
        "1d": {"lookback": [50, 100], "trend": [150, 200, 300], "threshold": [0.0, 0.05]}},
    ("macd_momentum", "trend"): {tf: {"fast": [8, 12, 16], "slow": [21, 26, 34], "signal": [5, 9]}
                                 for tf in ("15m", "1h", "4h", "1d")},
    ("rsi_mean_reversion", "base"): {tf: {"period": [7, 14, 21], "lower": [20, 25, 30], "upper": [70, 75, 80],
                                          "exit": [50]} for tf in ("15m", "1h", "4h", "1d")},
    ("bollinger_bands", "base"): {
        "15m": {"period": [48, 96, 192], "num_std": [2.0, 2.5, 3.0]},
        "1h": {"period": [20, 48, 96], "num_std": [2.0, 2.5, 3.0]},
        "4h": {"period": [10, 20, 40], "num_std": [2.0, 2.5, 3.0]},
        "1d": {"period": [10, 20, 40], "num_std": [1.5, 2.0, 2.5]}},
    ("donchian_breakout", "base"): {
        "15m": {"entry": [96, 192, 288, 480], "exit": [48, 96]},
        "1h": {"entry": [24, 48, 96, 168], "exit": [12, 24, 48]},
        "4h": {"entry": [12, 30, 60, 120], "exit": [6, 12, 24]},
        "1d": {"entry": [20, 55, 100], "exit": [10, 20]}},
    ("funding_rate", "base"): {
        "15m": {"lookback": [96, 288, 480], "upper": [0.0002, 0.0003, 0.0005], "lower": [-0.0001, 0.0]},
        "1h": {"lookback": [24, 72, 168], "upper": [0.0002, 0.0003, 0.0005], "lower": [-0.0001, 0.0]},
        "4h": {"lookback": [6, 18, 42], "upper": [0.0002, 0.0003, 0.0005], "lower": [-0.0001, 0.0]},
        "1d": {"lookback": [3, 7, 14], "upper": [0.0002, 0.0003, 0.0005], "lower": [-0.0001, 0.0]}},
    ("volume_breakout", "base"): {
        "15m": {"lookback": [96, 192, 384], "volume_mult": [2.0, 3.0, 4.0], "hold": [16, 48, 96]},
        "1h": {"lookback": [24, 48, 96], "volume_mult": [2.0, 3.0, 4.0], "hold": [4, 12, 24]},
        "4h": {"lookback": [12, 30, 60], "volume_mult": [2.0, 3.0, 4.0], "hold": [2, 6, 12]},
        "1d": {"lookback": [10, 20, 40], "volume_mult": [1.5, 2.0, 3.0], "hold": [2, 5, 10]}},
}

# fundamentos (escritos antes dos resultados); a direção ajusta as regras e os riscos
RATIONALE: dict[tuple[str, str], dict[str, str]] = {
    ("ema_crossover", "trend"): {
        "economic_rationale": "Tendências de cripto persistem porque a informação se difunde devagar e o fluxo segue "
                              "o desempenho recente; o cruzamento de médias captura essa persistência.",
        "inefficiency": "Subreação e comportamento de manada.",
        "favorable": "Tendências longas e persistentes.", "unfavorable": "Faixas laterais com cruzamentos repetidos.",
        "entry_exit": "Posição na direção do sinal de EMA(fast) − EMA(slow); troca quando o sinal inverte.",
        "risks": "Drawdowns em lateralização; giro e custos em timeframes curtos."},
    ("ema_crossover", "regime"): {
        "economic_rationale": "O prêmio de risco do ativo depende do regime: em regime de alta (média curta acima da "
                              "longa) a exposição comprada é remunerada; no regime oposto a vendida.",
        "inefficiency": "Persistência de regimes e prêmio de risco variável no tempo.",
        "favorable": "Regimes longos.", "unfavorable": "Alternância rápida de regimes.",
        "entry_exit": "Exposto só quando o regime (EMA longa) favorece a direção permitida; fora caso contrário.",
        "risks": "Atraso na troca de regime; exposição de um só lado."},
    ("trend_following", "trend"): {
        "economic_rationale": "Momentum de série temporal: o retorno passado de médio prazo prevê o sinal do retorno "
                              "futuro, principalmente quando confirmado pela tendência longa.",
        "inefficiency": "Subreação a notícias e fluxo que persegue desempenho.",
        "favorable": "Tendências persistentes.", "unfavorable": "Reversões rápidas.",
        "entry_exit": "Comprado se ROC(lookback) > threshold e preço > SMA(trend); vendido no simétrico; neutro "
                      "caso contrário.",
        "risks": "Quedas bruscas na virada; dependência de poucos períodos."},
    ("trend_following", "regime"): {
        "economic_rationale": "Filtro de regime de longo prazo: ficar exposto só quando o momentum e a média longa "
                              "concordam com a direção permitida evita boa parte dos regimes adversos.",
        "inefficiency": "Persistência de regimes de mercado.",
        "favorable": "Regimes longos na direção permitida.", "unfavorable": "Regimes curtos e alternados.",
        "entry_exit": "Exposto na direção permitida quando ROC(lookback) e SMA(trend) confirmam; fora caso contrário.",
        "risks": "Saída atrasada em quedas abruptas; exposição de um lado só."},
    ("macd_momentum", "trend"): {
        "economic_rationale": "A aceleração do momentum antecede continuação de curto prazo porque participantes "
                              "ancorados ajustam expectativas devagar.",
        "inefficiency": "Ancoragem e ajuste lento.",
        "favorable": "Tendências com aceleração.", "unfavorable": "Ruído alto e inversões frequentes.",
        "entry_exit": "Na direção de MACD − sinal; sempre posicionado após o aquecimento.",
        "risks": "Giro alto e custos."},
    ("rsi_mean_reversion", "base"): {
        "economic_rationale": "Extremos de RSI refletem pressão de fluxo impaciente (liquidações, pânico, euforia) "
                              "que paga pela liquidez e tende a reverter parcialmente.",
        "inefficiency": "Impacto de preço temporário.",
        "favorable": "Faixas laterais e liquidez alta.", "unfavorable": "Tendências fortes.",
        "entry_exit": "Compra com RSI < lower, vende com RSI > upper, sai quando o RSI cruza exit.",
        "risks": "Pegar faca caindo; custos em timeframes curtos."},
    ("bollinger_bands", "base"): {
        "economic_rationale": "Desvios de vários desvios-padrão da média recente são excessos temporários de "
                              "liquidez que tendem a voltar à média.",
        "inefficiency": "Prêmio de liquidez em choques de fluxo.",
        "favorable": "Choques isolados sem tendência.", "unfavorable": "Quebras de regime.",
        "entry_exit": "Compra abaixo da banda inferior, vende acima da superior, sai ao cruzar a média.",
        "risks": "Caudas gordas; perdas grandes em cascatas."},
    ("donchian_breakout", "base"): {
        "economic_rationale": "Depois de compressão de volatilidade, o rompimento da faixa aciona stops e "
                              "reposicionamento, e a expansão tende a continuar.",
        "inefficiency": "Concentração de stops e reavaliação lenta.",
        "favorable": "Transição de faixa para tendência.", "unfavorable": "Rompimentos falsos.",
        "entry_exit": "Entra no rompimento da máxima/mínima de entry barras; sai na mínima/máxima de exit barras.",
        "risks": "Sequências de rompimentos falsos; deslizamento."},
    ("funding_rate", "base"): {
        "economic_rationale": "Funding extremo revela posicionamento alavancado lotado; o lado contrário recebe "
                              "funding e se beneficia da desalavancagem.",
        "inefficiency": "Prêmio pago por especuladores alavancados.",
        "favorable": "Euforia ou pânico com funding extremo.", "unfavorable": "Funding alto persistente em tendência.",
        "entry_exit": "Vende quando a média do funding conhecido > upper; compra quando < lower.",
        "risks": "Ficar contra tendências longas."},
    ("volume_breakout", "base"): {
        "economic_rationale": "Rompimentos com volume anormal indicam fluxo informado que continua nas barras "
                              "seguintes.",
        "inefficiency": "Incorporação gradual de fluxo informado.",
        "favorable": "Choques de fluxo direcionais.", "unfavorable": "Picos de volume de liquidação que revertem.",
        "entry_exit": "Entra na direção do rompimento com volume > mult × média; mantém por hold barras.",
        "risks": "Poucas ocorrências; reversões depois de liquidações."},
}

DIRECTION_NOTE = {"long_short": "comprado e vendido", "long_only": "só comprado (vendido vira neutro)",
                  "short_only": "só vendido (comprado vira neutro)"}

REJECTION_RULE = ("Reprovada se falhar em qualquer gate ou controle adicional do protocolo gravado no registro "
                  "(Holm na família inteira do banco, Deflated Sharpe, Reality Check/SPA, custos 2x); "
                  "INCONCLUSIVA com dados ou operações insuficientes. Critérios nunca são alterados depois.")
