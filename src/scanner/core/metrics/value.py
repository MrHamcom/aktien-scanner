"""Value factor: earnings yield (EBIT / enterprise value) and free-cash-flow yield.

Decision 10 (01.12.2026): EBIT and free cash flow are averaged over the last `years` annual
reports (configured: 3), so a single peak year of a cyclical company (memory chips, container
shipping) does not make it look cheap. Enterprise value and market cap stay current.
"""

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


def _average(values: list[float | None]) -> tuple[float | None, int]:
    """Mean of the reported years (the latest must be reported) and how many were used."""
    if not values or values[0] is None:
        return None, 0
    known = [v for v in values if v is not None]
    return sum(known) / len(known), len(known)


def compute(s: StockInputs, market_cap_eur: float | None,
            rules: ValidationRules | None = None, years: int = 1) -> MetricResult:
    r = MetricResult()
    f_fx = s.financial_to_eur()
    if f_fx is None:
        r.missing("fx_missing", f"Bilanzwährung {s.financial_currency}")
        return r

    ebit = s.income.value(EBIT)
    ebit_avg, ebit_years = _average([s.income.value(EBIT, y) for y in range(years)])
    fcf_avg, fcf_years = _average([free_cash_flow(s.cashflow, y) for y in range(years)])
    if years > 1 and ebit_avg is not None and fcf_avg is not None and min(
            ebit_years, fcf_years) < years:
        r.flags.append("value_history_short")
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
    r.values["ebit_avg_eur"] = ebit_avg * f_fx if ebit_avg is not None else None
    r.values["fcf_avg_eur"] = fcf_avg * f_fx if fcf_avg is not None else None
    r.values["earnings_yield"] = ratio(r.values["ebit_avg_eur"], ev)
    r.values["fcf_yield"] = ratio(r.values["fcf_avg_eur"], market_cap_eur)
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
