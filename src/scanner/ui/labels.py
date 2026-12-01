"""German labels and value formats shared by the pages (factors, metrics, warning flags)."""

from __future__ import annotations

FACTOR_LABELS = {
    "value": "Bewertung",
    "quality": "Qualität",
    "momentum": "Momentum",
    "dividend": "Dividende",
}

FLAG_TEXT = {
    "dividend_cut": "Dividende gekürzt",
    "dividend_suspended": "Dividende ausgesetzt",
    "dividend_yield_high": "Dividendenrendite über 10 %",
    "dividend_not_covered": "Dividende nicht durch Free Cashflow gedeckt",
    "dividend_share_funded": "Aktienanzahl steigt trotz Dividende",
    "dividend_history_short": "Dividendenhistorie kurz",
    "debt_row_missing": "keine Schulden-Zeile (als 0 gewertet)",
    "debt_from_parts": "Schulden aus Einzelzeilen addiert",
    "value_history_short": "Bewertung aus weniger als 3 Jahren gemittelt",
    "fcf_history_short": "Free-Cashflow-Historie kürzer als 3 Jahre",
    "altman_unavailable": "Altman-Z nicht berechenbar (Filter übersprungen)",
    "roic_capped": "Kapitalrendite begrenzt (mehr Kasse als Kapital)",
    "negative_fcf": "Free Cashflow negativ (2 von 3 Jahren)",
    "altman_z_low": "Altman-Z unter Schwelle",
    "dilution": "Verwässerung über Schwelle",
}

# Longer explanation for the stock detail page
FLAG_HELP = {
    "dividend_cut": "Die Dividende des letzten Dividendenjahres lag mehr als 5 % unter dem "
                    "Vorjahr, oder die übliche Zahlung ist ausgeblieben.",
    "dividend_suspended": "In den letzten zwei Jahren wurde gezahlt, zuletzt aber nicht mehr.",
    "dividend_yield_high": "Eine Rendite über 10 % entsteht meist durch einen Kurseinbruch oder "
                           "eine nicht erkannte Sonderzahlung – von Hand prüfen.",
    "dividend_not_covered": "Die Dividende war im letzten Jahr höher als der Free Cashflow und "
                            "auch im 3-Jahres-Schnitt nicht gedeckt (oder der Free Cashflow war "
                            "negativ). Auf Dauer nur über Schulden oder Substanz finanzierbar.",
    "dividend_share_funded": "Die Aktienanzahl ist in 3 Jahren um mehr als 10 % gestiegen, "
                             "während Dividende gezahlt wurde.",
    "dividend_history_short": "Noch kein vollständiges Dividendenjahr in den Daten (z. B. "
                              "Neuzugang); Rendite aus den letzten 12 Monaten geschätzt.",
    "debt_row_missing": "Yahoo liefert keine Schulden-Zeile; die Schulden wurden als 0 gewertet. "
                        "Die Verschuldung kann dadurch zu günstig erscheinen.",
    "debt_from_parts": "Yahoo liefert keine Zeile „Total Debt“; die Schulden wurden aus "
                       "langfristigen, kurzfristigen Schulden und Leasing addiert.",
    "value_history_short": "Gewinn und Free Cashflow für die Bewertung werden über 3 Jahre "
                           "gemittelt; hier lagen weniger Jahre vor.",
    "fcf_history_short": "Weniger als 3 Jahre Free Cashflow vorhanden; die Prüfung auf negativen "
                         "Free Cashflow ist nur eingeschränkt möglich.",
    "altman_unavailable": "Für den Altman-Z fehlen Werte (häufig die Gewinnrücklagen in "
                          "IFRS-Berichten); die Prüfung wurde übersprungen.",
    "roic_capped": "Mehr Kasse als investiertes Kapital – die Kapitalrendite wurde auf 100 % "
                   "begrenzt, damit sie das Ranking nicht verzerrt.",
    "negative_fcf": "Der Free Cashflow war in mindestens 2 der letzten 3 Jahre negativ. "
                    "Bei Versorgern und Netzbetreibern oft planmäßig, sonst ein Warnsignal.",
    "altman_z_low": "Der Altman-Z liegt unter 1,8 (Zone erhöhter Ausfallgefahr). Für Versorger, "
                    "Netzbetreiber und Finanzierer nur eingeschränkt aussagekräftig.",
    "dilution": "Die Aktienanzahl ist in 12 Monaten um mehr als 10 % gestiegen.",
}

# Metric label, value format. Formats: pct, pct2, spct (with sign), times, score, years
METRICS: dict[str, tuple[str, str]] = {
    "earnings_yield": ("Gewinnrendite (EBIT Ø 3 J. / Unternehmenswert)", "pct"),
    "fcf_yield": ("Free-Cashflow-Rendite (Ø 3 J.)", "pct"),
    "roic": ("Kapitalrendite (ROIC)", "pct"),
    "piotroski": ("Piotroski F-Score (0–9)", "score"),
    "net_debt_to_ebitda": ("Nettoverschuldung / EBITDA", "times"),
    "momentum_12_1": ("Kursentwicklung 12 Monate ohne letzten Monat", "spct"),
    "sma200_distance": ("Abstand zur 200-Tage-Linie", "spct"),
    "dividend_yield": ("Dividendenrendite", "pct2"),
    "dividend_streak": ("Jahre ohne Kürzung", "years"),
    "dividend_growth": ("Dividendenwachstum pro Jahr (5 Jahre)", "spct"),
    "payout_fcf": ("Ausschüttungsquote (Free Cashflow)", "pct"),
    "payout_fcf_3y": ("Ausschüttungsquote (FCF, 3 Jahre)", "pct"),
    "payout_earnings": ("Ausschüttungsquote (Gewinn)", "pct"),
    "altman_z": ("Altman-Z", "ratio"),
    "market_cap_eur": ("Börsenwert", "bn"),
    "enterprise_value_eur": ("Unternehmenswert", "bn"),
    "avg_daily_value_eur": ("Ø Tagesumsatz (20 Tage)", "mn"),
    "share_change_1y": ("Veränderung Aktienanzahl (12 Monate)", "spct"),
    "dividend_frequency": ("Zahlungen pro Jahr", "count"),
    "special_dividends_5y": ("Sonderdividenden (5 Jahre)", "count"),
}


def _de(text: str) -> str:
    """English number format -> German (1,234.5 -> 1.234,5)."""
    return text.replace(",", "§").replace(".", ",").replace("§", ".")


def metric_value(metric: str, value: float | None) -> str:
    if value is None:
        return "–"
    kind = METRICS.get(metric, ("", "ratio"))[1]
    if kind == "pct":
        return _de(f"{value * 100:,.1f}") + " %"
    if kind == "pct2":
        return _de(f"{value * 100:,.2f}") + " %"
    if kind == "spct":
        return _de(f"{value * 100:+,.1f}") + " %"
    if kind == "times":
        return "Nettokasse" if value < 0 else _de(f"{value:,.1f}") + "×"
    if kind == "score":
        return _de(f"{value:.0f}" if float(value).is_integer() else f"{value:.1f}")
    if kind == "years":
        return f"{value:.0f} J."
    if kind == "bn":
        return _de(f"{value / 1e9:,.1f}") + " Mrd. €"
    if kind == "mn":
        return _de(f"{value / 1e6:,.0f}") + " Mio. €"
    if kind == "count":
        return f"{value:.0f}"
    return _de(f"{value:.2f}")


def score(value: float | None) -> str:
    return "–" if value is None else f"{value:.0f}"


def decimal(value: float | None, digits: int = 1) -> str:
    return "–" if value is None else _de(f"{value:,.{digits}f}")

# Flags that are warnings about the company (orange); all others are notes on the data (grey)
WARNING_FLAGS = {
    "negative_fcf", "altman_z_low", "dilution", "dividend_cut", "dividend_suspended",
    "dividend_yield_high", "dividend_not_covered", "dividend_share_funded",
}

NOT_IN_PROFILE_TEXT = {
    "non_payer": "zahlt keine Dividende",
    "streak_short": "weniger Jahre ohne Dividendenkürzung als verlangt",
    "dividend_trap": "Dividendenfalle",
    "factor_missing": "Faktor nicht berechenbar",
}
