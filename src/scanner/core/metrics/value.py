"""Value factor: earnings yield (EBIT / enterprise value) and free-cash-flow yield."""

from __future__ import annotations

from scanner.config import ValidationRules
from scanner.core.metrics.common import (
    CASH,
    EBIT,
    MINORITY_INTEREST,
    MetricResult,
    free_cash_flow,
    ratio,
    total_debt,
)
from scanner.core.metrics.inputs import StockInputs


def compute(s: StockInputs, market_cap_eur: float | None,
            rules: ValidationRules | None = None) -> MetricResult:
    r = MetricResult()
    f_fx = s.financial_to_eur()
    if f_fx is None:
        r.missing("fx_missing", f"Bilanzwährung {s.financial_currency}")
        return r

    ebit = s.income.value(EBIT)
    debt, debt_note = total_debt(s.balance)
    cash = s.balance.value(CASH)
    minority = s.balance.value(MINORITY_INTEREST) or 0.0
    fcf = free_cash_flow(s.cashflow)

    if ebit is None:
        r.missing("ebit_missing")
    if cash is None:
        r.missing("cash_missing")
    if fcf is None:
        r.missing("fcf_missing")
    # Yahoo sometimes reports only the leases as Total Debt (Carrefour 2025): fail closed
    if debt_note == "debt_inconsistent":
        r.missing("debt_inconsistent", "Total Debt kleiner als die Finanzschulden")
    elif debt_note:
        r.flags.append(debt_note)

    ev = None
    if market_cap_eur is not None and cash is not None and debt is not None:
        ev = market_cap_eur + (debt + minority - cash) * f_fx
        r.values["enterprise_value_eur"] = ev
        if ev <= 0:
            r.missing("ev_nonpositive", f"EV {ev:,.0f} €")
            ev = None

    r.values["ebit_eur"] = ebit * f_fx if ebit is not None else None
    r.values["fcf_eur"] = fcf * f_fx if fcf is not None else None
    r.values["earnings_yield"] = ratio(r.values["ebit_eur"], ev)
    r.values["fcf_yield"] = ratio(r.values["fcf_eur"], market_cap_eur)
    limit = rules.max_plausible_value_yield if rules else None
    if limit is not None:
        for name in ("earnings_yield", "fcf_yield"):
            v = r.values[name]
            if v is not None and v > limit:  # large negative yields are real losses
                r.missing("value_implausible",
                          f"{'EBIT/EV' if name == 'earnings_yield' else 'FCF-Rendite'} "
                          f"{v:.0%} – Einheit/Währung prüfen")
                break
    return r
