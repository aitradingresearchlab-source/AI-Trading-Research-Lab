"""Núcleo de simulação barra a barra (determinístico, compatível com Numba).

REGRAS DE EXECUÇÃO (explícitas; ver docs/BACKTEST_ENGINE.md):

1. `desired[t]` é a exposição-alvo que PODE ser executada na barra t. Ela já foi
   deslocada pelo chamador: desired[t] = alvo decidido no fechamento da barra
   t - delay (delay >= 1). O núcleo nunca vê o alvo da própria barra.
2. Ordem por sinal: preenchida no ABERTURA da barra t (fill_close=False) ou no
   FECHAMENTO da barra t (fill_close=True), sempre com slippage contra nós.
3. Barra sem negociação (tradable=False): nenhuma ordem é preenchida; a ordem
   fica pendente para a próxima barra negociada (sem preço inventado).
4. Stop-loss / trailing / take-profit são verificados com máxima e mínima da
   barra. Se a barra ABRE além do stop, o preenchimento é no preço de abertura
   (gap). Se stop e alvo couberem na mesma barra, assume-se o STOP (pessimista).
   O trailing usa o extremo até a barra ANTERIOR (a ordem intrabarra é
   desconhecida).
5. Liquidação simulada: se o patrimônio no pior preço da barra ficar abaixo da
   margem de manutenção, a posição é encerrada no pior preço da barra.
6. Funding: `funding[t]` é a soma das taxas dos eventos ocorridos durante a
   barra t (até o seu fim). Pagamento = quantidade * fechamento * taxa
   (long paga taxa positiva, short recebe).
7. Controle de drawdown: medido no fechamento; ao atingir o limite, a posição é
   zerada na PRÓXIMA oportunidade de execução, e a estratégia fica parada
   (para sempre, ou por `dd_cooldown` barras).
8. Após saída por stop/alvo/liquidação, não há reentrada na mesma direção até
   o sinal mudar (ir a zero ou inverter).

Contabilidade: patrimônio E marcado a mercado; posição em unidades q.
Ordem para exposição x ao preço P: q_alvo = x * E / P, com E antes dos custos da ordem
(mesma convenção do VectorBT `targetpercent`, verificada nos testes).
Custo de cada execução de |dq| unidades: slippage = |dq|*P*slip e
taxa = |dq|*P*(1±slip)*fee. Inversão long->short = duas pernas no mesmo preço.
"""

from __future__ import annotations

import numpy as np

from ._jit import maybe_njit

# Colunas da matriz de operações (trades)
T_ENTRY_IDX, T_EXIT_IDX, T_SIDE, T_ENTRY_PX, T_EXIT_PX, T_MAX_QTY, T_START_EQ, T_PNL, \
    T_FEES, T_SLIP, T_FUNDING, T_REASON, T_BARS, T_RET = range(14)
N_TRADE_COLS = 14

EXIT_REASONS = {0: "sinal", 1: "stop_loss", 2: "take_profit", 3: "trailing_stop",
                4: "liquidacao", 5: "drawdown", 6: "ruina", 7: "aberta"}

# Contadores de eventos
C_DEFERRED, C_SL, C_TP, C_TRAIL, C_LIQ, C_DD, C_RUIN, C_ORDERS = range(8)
N_COUNTERS = 8


@maybe_njit
def _sign(x):
    if x > 0.0:
        return 1.0
    if x < 0.0:
        return -1.0
    return 0.0


@maybe_njit
def _execute(E, q, dq, price, fee, slip):
    """Executa dq unidades ao preço de referência `price` (E já marcado em `price`).
    Devolve (E_novo, q_novo, preço_de_preenchimento, taxa, slippage)."""
    a = abs(dq)
    fill = price * (1.0 + slip) if dq > 0.0 else price * (1.0 - slip)
    slip_cost = a * price * slip
    fee_cost = a * fill * fee
    return E - slip_cost - fee_cost, q + dq, fill, fee_cost, slip_cost


@maybe_njit
def simulate_kernel(op, hi, lo, cl, tradable, desired, funding, start,
                    e0, fee, slip, fill_close, sl, tp, trail, mmr,
                    dd_limit, dd_cooldown, band):
    n = op.shape[0]
    equity = np.full(n, np.nan)
    qty = np.zeros(n)
    expo = np.zeros(n)
    fees_b = np.zeros(n)
    slip_b = np.zeros(n)
    fund_b = np.zeros(n)
    turn_b = np.zeros(n)
    trades = np.full((n + 1, N_TRADE_COLS), np.nan)
    counters = np.zeros(N_COUNTERS)
    nt = 0

    E = e0
    q = 0.0
    last = op[start] if start < n else 0.0
    held = 0.0          # exposição-alvo da última ordem executada
    entry_px = 0.0      # preço médio de entrada (com slippage)
    extreme = 0.0       # melhor preço desde a entrada (até a barra anterior)
    block = 0.0         # direção bloqueada após stop/alvo/liquidação
    peak = e0
    halted = False
    cooldown = 0
    dd_pending = False
    ruined = False
    # acumuladores da operação aberta
    tr_open = False
    tr_entry_idx = 0
    tr_side = 0.0
    tr_start_eq = 0.0
    tr_fees = 0.0
    tr_slip = 0.0
    tr_fund = 0.0
    tr_maxq = 0.0

    for t in range(start, n):
        if ruined:
            equity[t] = 0.0
            continue
        # 1) marca a mercado na abertura
        E += q * (op[t] - last)
        last = op[t]

        # alvo efetivo desta barra
        d = desired[t]
        if d != d:  # NaN -> sem posição
            d = 0.0
        forced = False
        if halted or cooldown > 0 or dd_pending:
            if d != 0.0 or q != 0.0:
                forced = True
            d = 0.0
        if block != 0.0:
            if _sign(d) == block:
                d = 0.0
            else:
                block = 0.0

        for phase in range(2):
            # phase 0: ordem na abertura (se fill_close=False) e stops
            # phase 1: marca no fechamento e ordem no fechamento (se fill_close=True)
            if phase == 1:
                E += q * (cl[t] - last)
                last = cl[t]
            order_now = (phase == 0 and not fill_close) or (phase == 1 and fill_close)
            if order_now and d != held:
                need = (d == 0.0) or (held == 0.0) or (_sign(d) != _sign(held)) or (abs(d - held) > band)
                if need:
                    if not tradable[t]:
                        counters[C_DEFERRED] += 1.0
                    else:
                        P = last
                        counters[C_ORDERS] += 1.0
                        # tamanho-alvo calculado com o patrimônio ANTES dos custos desta ordem
                        target_q = d * E / P if E > 0.0 else 0.0
                        # perna de fechamento (zerar ou inverter)
                        if q != 0.0 and (d == 0.0 or _sign(d) != _sign(q)):
                            dq = -q
                            E, q, fill, fc, sc = _execute(E, q, dq, P, fee, slip)
                            q = 0.0
                            fees_b[t] += fc
                            slip_b[t] += sc
                            turn_b[t] += abs(dq) * P
                            tr_fees += fc
                            tr_slip += sc
                            trades[nt, T_ENTRY_IDX] = tr_entry_idx
                            trades[nt, T_EXIT_IDX] = t
                            trades[nt, T_SIDE] = tr_side
                            trades[nt, T_ENTRY_PX] = entry_px
                            trades[nt, T_EXIT_PX] = fill
                            trades[nt, T_MAX_QTY] = tr_maxq
                            trades[nt, T_START_EQ] = tr_start_eq
                            trades[nt, T_PNL] = E - tr_start_eq
                            trades[nt, T_FEES] = tr_fees
                            trades[nt, T_SLIP] = tr_slip
                            trades[nt, T_FUNDING] = tr_fund
                            trades[nt, T_REASON] = 5.0 if forced else 0.0
                            trades[nt, T_BARS] = t - tr_entry_idx
                            trades[nt, T_RET] = (E - tr_start_eq) / tr_start_eq
                            nt += 1
                            tr_open = False
                        if d != 0.0 and E > 0.0:
                            dq = target_q - q
                            if dq != 0.0:
                                if not tr_open:
                                    tr_open = True
                                    tr_entry_idx = t
                                    tr_side = _sign(target_q)
                                    tr_start_eq = E
                                    tr_fees = 0.0
                                    tr_slip = 0.0
                                    tr_fund = 0.0
                                    tr_maxq = 0.0
                                    entry_px = 0.0
                                    extreme = P
                                q_before = q
                                E, q, fill, fc, sc = _execute(E, q, dq, P, fee, slip)
                                if abs(q) > abs(q_before):
                                    entry_px = (entry_px * abs(q_before) + fill * abs(dq)) / abs(q)
                                fees_b[t] += fc
                                slip_b[t] += sc
                                turn_b[t] += abs(dq) * P
                                tr_fees += fc
                                tr_slip += sc
                                if abs(q) > tr_maxq:
                                    tr_maxq = abs(q)
                        held = d
                        if forced and dd_pending:
                            counters[C_DD] += 1.0
                            dd_pending = False
                            if dd_cooldown < 0:
                                halted = True
                            else:
                                cooldown = dd_cooldown
                elif not need:
                    pass
            elif order_now and dd_pending and q == 0.0:
                # gatilho de drawdown sem posição aberta: apenas ativa a pausa
                counters[C_DD] += 1.0
                dd_pending = False
                if dd_cooldown < 0:
                    halted = True
                else:
                    cooldown = dd_cooldown

            # stops: só na fase 0, e só se houver posição (inclusive aberta nesta abertura)
            if phase == 0 and q != 0.0 and tradable[t]:
                side = _sign(q)
                exit_px = -1.0
                reason = -1.0
                if side > 0.0:
                    stop = -np.inf
                    sreason = 1.0
                    if sl > 0.0:
                        stop = entry_px * (1.0 - sl)
                    if trail > 0.0:
                        tl = extreme * (1.0 - trail)
                        if tl > stop:
                            stop = tl
                            sreason = 3.0
                    target = entry_px * (1.0 + tp) if tp > 0.0 else np.inf
                    if op[t] <= stop and last == op[t] and not (t == tr_entry_idx and fill_close):
                        exit_px = op[t]
                        reason = sreason
                    elif lo[t] <= stop:
                        exit_px = stop
                        reason = sreason
                    elif hi[t] >= target:
                        exit_px = target if target > op[t] else op[t]
                        reason = 2.0
                else:
                    stop = np.inf
                    sreason = 1.0
                    if sl > 0.0:
                        stop = entry_px * (1.0 + sl)
                    if trail > 0.0:
                        tl = extreme * (1.0 + trail)
                        if tl < stop:
                            stop = tl
                            sreason = 3.0
                    target = entry_px * (1.0 - tp) if tp > 0.0 else -np.inf
                    if op[t] >= stop and last == op[t]:
                        exit_px = op[t]
                        reason = sreason
                    elif hi[t] >= stop:
                        exit_px = stop
                        reason = sreason
                    elif lo[t] <= target:
                        exit_px = target if target < op[t] else op[t]
                        reason = 2.0
                if reason < 0.0 and mmr >= 0.0:
                    worst = lo[t] if side > 0.0 else hi[t]
                    e_worst = E + q * (worst - last)
                    if e_worst <= mmr * abs(q) * worst:
                        exit_px = worst
                        reason = 4.0
                if reason >= 0.0:
                    E += q * (exit_px - last)
                    last = exit_px
                    dq = -q
                    E, q, fill, fc, sc = _execute(E, q, dq, exit_px, fee, slip)
                    q = 0.0
                    if E < 0.0:
                        E = 0.0
                    fees_b[t] += fc
                    slip_b[t] += sc
                    turn_b[t] += abs(dq) * exit_px
                    tr_fees += fc
                    tr_slip += sc
                    trades[nt, T_ENTRY_IDX] = tr_entry_idx
                    trades[nt, T_EXIT_IDX] = t
                    trades[nt, T_SIDE] = tr_side
                    trades[nt, T_ENTRY_PX] = entry_px
                    trades[nt, T_EXIT_PX] = fill
                    trades[nt, T_MAX_QTY] = tr_maxq
                    trades[nt, T_START_EQ] = tr_start_eq
                    trades[nt, T_PNL] = E - tr_start_eq
                    trades[nt, T_FEES] = tr_fees
                    trades[nt, T_SLIP] = tr_slip
                    trades[nt, T_FUNDING] = tr_fund
                    trades[nt, T_REASON] = reason
                    trades[nt, T_BARS] = t - tr_entry_idx
                    trades[nt, T_RET] = (E - tr_start_eq) / tr_start_eq
                    nt += 1
                    tr_open = False
                    if reason == 1.0:
                        counters[C_SL] += 1.0
                    elif reason == 2.0:
                        counters[C_TP] += 1.0
                    elif reason == 3.0:
                        counters[C_TRAIL] += 1.0
                    else:
                        counters[C_LIQ] += 1.0
                    block = side
                    held = 0.0

        # 2) funding (posição mantida durante a barra)
        if q != 0.0 and funding[t] != 0.0:
            pay = q * cl[t] * funding[t]
            E -= pay
            fund_b[t] += pay
            tr_fund += pay

        # 3) extremo para trailing (vale a partir da próxima barra)
        if q > 0.0 and hi[t] > extreme:
            extreme = hi[t]
        elif q < 0.0 and lo[t] < extreme:
            extreme = lo[t]

        # 4) ruína
        if E <= 0.0:
            E = 0.0
            if tr_open:
                trades[nt, T_ENTRY_IDX] = tr_entry_idx
                trades[nt, T_EXIT_IDX] = t
                trades[nt, T_SIDE] = tr_side
                trades[nt, T_ENTRY_PX] = entry_px
                trades[nt, T_EXIT_PX] = cl[t]
                trades[nt, T_MAX_QTY] = tr_maxq
                trades[nt, T_START_EQ] = tr_start_eq
                trades[nt, T_PNL] = -tr_start_eq
                trades[nt, T_FEES] = tr_fees
                trades[nt, T_SLIP] = tr_slip
                trades[nt, T_FUNDING] = tr_fund
                trades[nt, T_REASON] = 6.0
                trades[nt, T_BARS] = t - tr_entry_idx
                trades[nt, T_RET] = -1.0
                nt += 1
                tr_open = False
            q = 0.0
            ruined = True
            counters[C_RUIN] += 1.0

        # 5) controle de drawdown (medido no fechamento)
        if cooldown > 0:
            cooldown -= 1
            if cooldown == 0:
                peak = E
        if E > peak:
            peak = E
        if dd_limit > 0.0 and not halted and cooldown == 0 and not dd_pending and not ruined:
            if E <= peak * (1.0 - dd_limit):
                dd_pending = True

        equity[t] = E
        qty[t] = q
        expo[t] = q * cl[t] / E if E > 0.0 else 0.0

    # operação ainda aberta no fim: registrada como "aberta" (sem custo de saída)
    if tr_open and n > start:
        t = n - 1
        trades[nt, T_ENTRY_IDX] = tr_entry_idx
        trades[nt, T_EXIT_IDX] = t
        trades[nt, T_SIDE] = tr_side
        trades[nt, T_ENTRY_PX] = entry_px
        trades[nt, T_EXIT_PX] = cl[t]
        trades[nt, T_MAX_QTY] = tr_maxq
        trades[nt, T_START_EQ] = tr_start_eq
        trades[nt, T_PNL] = E - tr_start_eq
        trades[nt, T_FEES] = tr_fees
        trades[nt, T_SLIP] = tr_slip
        trades[nt, T_FUNDING] = tr_fund
        trades[nt, T_REASON] = 7.0
        trades[nt, T_BARS] = t - tr_entry_idx
        trades[nt, T_RET] = (E - tr_start_eq) / tr_start_eq
        nt += 1

    return equity, qty, expo, fees_b, slip_b, fund_b, turn_b, trades[:nt], counters
