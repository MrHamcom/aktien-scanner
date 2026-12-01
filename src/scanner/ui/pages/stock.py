"""Stock detail: metrics with percentiles, price chart, dividend history, flags, rank reasons."""

from __future__ import annotations

from datetime import timedelta
from urllib.parse import quote

from nicegui import ui

from scanner.config import FACTORS, ScannerConfig
from scanner.core import report, store
from scanner.core.scoring import LEVEL_LABELS
from scanner.core.validate import RATED
from scanner.ui.labels import (
    FACTOR_LABELS,
    FLAG_HELP,
    FLAG_TEXT,
    METRICS,
    NOT_IN_PROFILE_TEXT,
    WARNING_FLAGS,
    decimal,
    metric_value,
    score,
)
from scanner.ui.layout import empty_state
from scanner.ui.pages.data_quality import REASON_TEXT, STAGE_LABELS

GRID_LINE = {"lineStyle": {"color": "rgba(128, 128, 128, 0.2)"}}

INFO_METRICS = ("market_cap_eur", "enterprise_value_eur", "avg_daily_value_eur", "altman_z",
                "share_change_1y", "payout_fcf_3y", "payout_earnings", "dividend_frequency",
                "special_dividends_5y")


def _percentile_bar(percentile: float | None) -> None:
    if percentile is None:
        ui.label("–").classes("w-40 text-right as-muted")
        return
    with ui.row().classes("w-40 items-center no-wrap gap-2"):
        ui.linear_progress(value=percentile / 100, show_value=False).props(
            "rounded size=8px").classes("flex-1")
        ui.label(f"{percentile:.0f}").classes("w-7 text-right text-sm font-medium")


def _metric_value_text(metric: str, value: float | None, metrics: dict) -> str:
    if metric == "payout_fcf" and value is None and metrics.get("is_payer") and (
            (metrics.get("fcf_eur") or 0) <= 0):
        return "Free Cashflow negativ"
    if metric.startswith(("dividend_", "payout_")) and not metrics.get("is_payer"):
        return "keine Dividende"
    return metric_value(metric, value)


def _factor_card(config: ScannerConfig, detail: report.StockDetail, factor: str,
                 profile: str) -> None:
    metrics = detail.evaluation.metrics
    row = detail.rankings.get(profile)
    profile_ranks = row.metrics if row and row.rank else {}
    factor_score = detail.score.factors.get(factor) if detail.score else None
    if row and row.rank and row.factors.get(factor) is not None:
        factor_score = row.factors[factor]
    with ui.card().classes("as-card p-5 gap-2"):
        with ui.row().classes("w-full items-baseline justify-between"):
            ui.label(FACTOR_LABELS[factor]).classes("text-lg font-medium")
            ui.label(score(factor_score)).classes("as-kpi")
        for metric, direction in config.ranking.factors[factor].items():
            ranked = profile_ranks.get(metric) or (
                detail.score.metrics.get(metric) if detail.score else None)
            with ui.row().classes("w-full items-center no-wrap gap-3"):
                with ui.column().classes("flex-1 gap-0"):
                    ui.label(METRICS.get(metric, (metric, ""))[0]).classes("text-sm")
                    hint = ("↑ höher ist besser" if direction == "higher"
                            else "↓ niedriger ist besser")
                    if ranked and ranked[2]:
                        hint += f" · verglichen mit {ranked[3]} Aktien"
                        if metric in profile_ranks:
                            hint += " des Profils"
                    ui.label(hint).classes("text-xs as-muted")
                ui.label(_metric_value_text(metric, metrics.get(metric), metrics)).classes(
                    "w-32 text-right font-medium")
                _percentile_bar(ranked[1] if ranked else None)
        ui.label("Balken: Perzentil in der Vergleichsgruppe (100 = beste)").classes(
            "text-xs as-muted")


def _why(config: ScannerConfig, detail: report.StockDetail, profile: str) -> None:
    row = detail.rankings.get(profile)
    label = config.profiles[profile].label
    with ui.card().classes("as-card w-full p-6 gap-3"):
        ui.label(f"Warum dieser Rang? – Profil „{label}“").classes("text-lg font-medium")
        if row is None or row.rank is None or detail.score is None:
            reason = NOT_IN_PROFILE_TEXT.get(row.excluded or "", row.excluded) if row else "–"
            extra = f" ({row.detail})" if row and row.detail else ""
            ui.label(f"Nicht in diesem Profil: {reason}{extra}.").classes("text-sm")
            return
        total = detail.ranked_counts.get(profile, 0)
        ui.label(f"Rang {row.rank} von {total} · Score {decimal(row.score)} von 100").classes(
            "text-sm")
        for factor in FACTORS:
            weight = row.weights.get(factor)
            factor_score = (row.factors.get(factor) if row.factors
                            else detail.score.factors.get(factor))
            with ui.row().classes("w-full items-center no-wrap gap-3"):
                ui.label(FACTOR_LABELS[factor]).classes("w-28 shrink-0")
                if weight is None or factor_score is None:
                    ui.label("nicht berücksichtigt (keine Dividende, Gewicht umverteilt)"
                             if factor == "dividend" else "nicht berücksichtigt").classes(
                        "text-sm as-muted")
                    continue
                contribution = weight * factor_score
                ui.linear_progress(value=factor_score / 100, show_value=False).props(
                    "rounded size=12px").classes("flex-1")
                ui.label(f"{decimal(factor_score)} × {decimal(weight * 100)} % = "
                         f"{decimal(contribution)}").classes("w-52 text-right text-sm")
        merged = {**detail.score.metrics, **row.metrics}
        ranked = [(m, v[1]) for m, v in merged.items() if v[1] is not None]
        ranked.sort(key=lambda item: item[1])
        if len(ranked) >= 4:
            strong = ", ".join(f"{METRICS[m][0]} ({p:.0f})" for m, p in ranked[-2:][::-1])
            weak = ", ".join(f"{METRICS[m][0]} ({p:.0f})" for m, p in ranked[:2])
            ui.label(f"Stärken: {strong}. Schwächen: {weak}.").classes("text-sm")
        ui.label("Balken: Faktor-Score (0–100). Score = Summe der Beiträge (Faktor-Score × "
                 "Gewicht). Faktor-Score = Mittel der Perzentile seiner Kennzahlen."
                 ).classes("text-xs as-muted")


def _price_chart(detail: report.StockDetail) -> None:
    h = detail.history
    with ui.card().classes("as-card w-full p-6 gap-2"):
        ui.label("Kursverlauf 1 Jahr").classes("text-lg font-medium")
        if h is None or not h.dates:
            ui.label("Keine Kursdaten").classes("as-muted")
            return
        start = h.dates[-1] - timedelta(days=365)
        idx = [i for i, d in enumerate(h.dates) if d >= start]
        sma = []
        for i in idx:
            window = h.close[max(0, i - 199):i + 1]
            sma.append(round(sum(window) / len(window), 4) if len(window) >= 200 else None)
        ui.echart({
            "tooltip": {"trigger": "axis"},
            "legend": {"data": ["Kurs", "200-Tage-Linie"], "bottom": 0},
            "grid": {"left": 50, "right": 20, "top": 20, "bottom": 50},
            "xAxis": {"type": "category", "data": [h.dates[i].isoformat() for i in idx]},
            "yAxis": {"type": "value", "scale": True, "splitLine": GRID_LINE},
            "series": [
                {"name": "Kurs", "type": "line", "showSymbol": False,
                 "data": [round(h.close[i], 4) for i in idx], "lineStyle": {"width": 2}},
                {"name": "200-Tage-Linie", "type": "line", "showSymbol": False, "data": sma,
                 "lineStyle": {"width": 1, "type": "dashed"}},
            ],
        }).classes("w-full h-72")
        ui.label(f"In {h.currency or 'Handelswährung'}, nicht dividendenbereinigt").classes(
            "text-xs as-muted")


def _dividend_chart(detail: report.StockDetail) -> None:
    d = detail.dividends
    with ui.card().classes("as-card w-full p-6 gap-2"):
        ui.label("Dividendenhistorie").classes("text-lg font-medium")
        if d is None or not d.annual:
            ui.label("Keine regulären Dividenden in den Daten").classes("as-muted")
            return
        years = sorted(d.annual)[-15:]
        specials: dict[int, float] = {}
        for day, amount in d.specials:
            specials[day.year] = specials.get(day.year, 0.0) + amount
        ui.echart({
            "tooltip": {"trigger": "axis"},
            "legend": {"data": ["regulär", "Sonderdividende"], "bottom": 0},
            "grid": {"left": 50, "right": 20, "top": 20, "bottom": 50},
            "xAxis": {"type": "category", "data": [str(y) for y in years]},
            "yAxis": {"type": "value", "splitLine": GRID_LINE},
            "series": [
                {"name": "regulär", "type": "bar", "stack": "d",
                 "data": [round(d.annual[y], 4) for y in years]},
                {"name": "Sonderdividende", "type": "bar", "stack": "d",
                 "data": [round(specials.get(y, 0.0), 4) or None for y in years]},
            ],
        }).classes("w-full h-64")
        currency = detail.history.currency if detail.history else None
        ui.label(
            f"Je Aktie in {currency or 'Handelswährung'}, splitbereinigt, je Dividendenjahr "
            f"({d.frequency or '?'} {'Zahlung' if d.frequency == 1 else 'Zahlungen'} pro Jahr)."
            " Sonderdividenden nach Kalenderjahr; sie "
            "zählen nicht zur Rendite."
        ).classes("text-xs as-muted")


def render(config: ScannerConfig, key: str, run_id: int | None = None,
           profile: str | None = None) -> None:
    runs = store.evaluated_runs()
    selected = run_id if run_id in runs else (runs[0] if runs else None)
    detail = report.stock_detail(selected, key, config) if selected else None
    profile = profile if profile in config.profiles else next(iter(config.profiles))
    back = f"/rangliste?run={selected}&profile={profile}" if selected else "/rangliste"
    ui.button("Zur Rangliste", icon="arrow_back", on_click=lambda: ui.navigate.to(back)).props(
        "flat no-caps")
    if detail is None:
        empty_state("search_off", "Aktie nicht gefunden",
                    f"„{key}“ ist im gewählten Lauf nicht enthalten.")
        return

    e = detail.entry
    with ui.column().classes("gap-1"):
        ui.label(e.name if e else key).classes("text-2xl font-semibold")
        parts = [key, e.country if e else "", e.region or "" if e else "", e.sector if e else ""]
        ui.label(" · ".join(p for p in parts if p)).classes("as-muted")
        ui.label(f"Lauf {detail.run_id}" + (f" · Stand {detail.as_of:%d.%m.%Y}"
                                            if detail.as_of else "")).classes("text-xs as-muted")

    ev = detail.evaluation
    if ev.status != RATED:
        with ui.card().classes("as-card w-full p-6 gap-1"):
            ui.label(f"Nicht bewertet: {STAGE_LABELS.get(ev.status, ev.status)}").classes(
                "text-lg font-medium text-warning")
            ui.label(REASON_TEXT.get(ev.reason or "", ev.reason or "")
                     + (f" – {ev.detail}" if ev.detail else "")).classes("text-sm")

    with ui.grid(columns="repeat(auto-fit, minmax(240px, 1fr))").classes("w-full gap-4"):
        for key_, prof in config.profiles.items():
            row = detail.rankings.get(key_)
            with ui.card().classes("as-card p-5 gap-1"):
                ui.label(f"Profil „{prof.label}“").classes("text-sm as-muted")
                if row and row.rank:
                    ui.label(f"Rang {row.rank}").classes("as-kpi")
                    ui.label(f"von {detail.ranked_counts.get(key_, 0)} · Score "
                             f"{decimal(row.score)}").classes("text-xs as-muted")
                else:
                    ui.label("–").classes("as-kpi")
                    reason = NOT_IN_PROFILE_TEXT.get(row.excluded or "", "") if row else ""
                    ui.label(reason or "nicht bewertet").classes("text-xs as-muted")
        level = detail.score and next((v[2] for v in detail.score.metrics.values() if v[2]),
                                      None)
        with ui.card().classes("as-card p-5 gap-1"):
            ui.label("Vergleichsgruppe").classes("text-sm as-muted")
            ui.label(LEVEL_LABELS.get(level or "", "–")).classes("text-lg font-medium")
            ui.label(f"{e.sector if e else ''} · {e.region if e else ''}").classes(
                "text-xs as-muted")

    if detail.score:
        ui.toggle({k: f"Sicht „{p.label}“" for k, p in config.profiles.items()}, value=profile,
                  on_change=lambda e: ui.navigate.to(
                      f"/aktie/{quote(key, safe='')}?run={detail.run_id}&profile={e.value}")
                  ).props("unelevated rounded no-caps")
        _why(config, detail, profile)
        with ui.grid(columns="repeat(auto-fit, minmax(420px, 1fr))").classes("w-full gap-4"):
            for factor in FACTORS:
                _factor_card(config, detail, factor, profile)

    with ui.card().classes("as-card w-full p-6 gap-2"):
        ui.label("Warnhinweise und Datenhinweise").classes("text-lg font-medium")
        if not ev.flags:
            ui.label("Keine").classes("as-muted")
        for flag in ev.flags:
            warning = flag in WARNING_FLAGS
            with ui.row().classes("w-full items-start no-wrap gap-3"):
                ui.icon("warning" if warning else "info", size="22px").classes(
                    "text-warning" if warning else "as-muted")
                with ui.column().classes("gap-0"):
                    ui.label(FLAG_TEXT.get(flag, flag)).classes("font-medium")
                    ui.label(FLAG_HELP.get(flag, "")).classes("text-sm as-muted")

    with ui.grid(columns="repeat(auto-fit, minmax(420px, 1fr))").classes("w-full gap-4"):
        _price_chart(detail)
        _dividend_chart(detail)

    with ui.card().classes("as-card w-full p-6 gap-1"):
        ui.label("Weitere Kennzahlen").classes("text-lg font-medium mb-1")
        for metric in INFO_METRICS:
            with ui.row().classes("w-full justify-between no-wrap gap-4 py-0.5"):
                ui.label(METRICS[metric][0]).classes("as-muted")
                ui.label(_metric_value_text(metric, ev.metrics.get(metric), ev.metrics)
                         if metric.startswith(("payout_", "dividend_")) else
                         metric_value(metric, ev.metrics.get(metric))).classes("font-medium")
        ui.label("Beträge in EUR umgerechnet. Entwicklungsdaten, keine Anlageberatung.").classes(
            "text-xs as-muted mt-2")


def link(key: str, run_id: int, profile: str) -> str:
    return f"/aktie/{quote(key, safe='')}?run={run_id}&profile={profile}"
