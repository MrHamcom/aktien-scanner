"""Read-only views of a scored run for the UI and the CSV export (no network access)."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from scanner.config import FACTORS, ScannerConfig
from scanner.core import store
from scanner.core.metrics.dividend import DividendHistory, analyse
from scanner.core.metrics.inputs import PriceHistory
from scanner.core.scoring import score_run

# Metrics written to the CSV export (in this order)
EXPORT_METRICS: tuple[str, ...] = (
    "market_cap_eur", "earnings_yield", "fcf_yield", "roic", "piotroski", "net_debt_to_ebitda",
    "momentum_12_1", "sma200_distance", "dividend_yield", "dividend_streak", "dividend_growth",
    "payout_fcf", "altman_z",
)


@dataclass
class RankedStock:
    key: str
    name: str
    country: str
    region: str
    sector: str
    rank: int | None
    score: float | None
    factors: dict[str, float | None]
    flags: list[str]
    metrics: dict[str, float | None]
    weights: dict[str, float] = field(default_factory=dict)
    excluded: str | None = None
    detail: str | None = None


def ensure_scored(run_id: int, config: ScannerConfig, db_path: Path | None = None) -> bool:
    """Score an evaluated run that has no ranking yet (e.g. evaluated by an older version).
    Returns False if the run is not evaluated."""
    if store.get_scoring_info(run_id, db_path) is not None:
        return True
    if not store.get_evaluations(run_id, db_path):
        return False
    score_run(run_id, config, db_path)
    return True


def ranking(run_id: int, profile: str, db_path: Path | None = None,
            include_excluded: bool = False) -> list[RankedStock]:
    """The ranking of one profile, joined with names, sectors, factor scores and flags."""
    entries = {e.yahoo_ticker: e for e in store.get_start_list(run_id, db_path) if e.yahoo_ticker}
    evaluations = {e.key: e for e in store.get_evaluations(run_id, db_path)}
    scores = store.get_scores(run_id, db_path)
    result: list[RankedStock] = []
    for row in store.get_rankings(run_id, profile, db_path):
        if row.rank is None and not include_excluded:
            continue
        entry = entries.get(row.key)
        ev = evaluations.get(row.key)
        score = scores.get(row.key)
        result.append(RankedStock(
            key=row.key,
            name=entry.name if entry else row.key,
            country=entry.country if entry else "",
            region=(entry.region or "") if entry else "",
            sector=entry.sector if entry else "",
            rank=row.rank, score=row.score,
            # factor scores as used in this profile (dividend may be profile-specific)
            factors=dict(row.factors) if row.factors else (dict(score.factors) if score else {}),
            flags=list(ev.flags) if ev else [],
            metrics=dict(ev.metrics) if ev else {},
            weights=row.weights, excluded=row.excluded, detail=row.detail,
        ))
    return result


def to_csv(rows: list[RankedStock], profile_label: str, run_id: int) -> str:
    """CSV for Excel (semicolon, decimal comma, UTF-8 with BOM)."""
    buffer = io.StringIO()
    buffer.write("﻿")
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(["Lauf", "Profil", "Rang", "Ticker", "Name", "Land", "Region", "Sektor",
                     "Score", *[f"Score {f}" for f in FACTORS], *EXPORT_METRICS, "Warnhinweise"])

    def number(value: float | None, digits: int = 4) -> str:
        return "" if value is None else f"{value:.{digits}f}".replace(".", ",")

    for r in rows:
        writer.writerow([
            run_id, profile_label, r.rank or "", r.key, r.name, r.country, r.region, r.sector,
            number(r.score, 1), *[number(r.factors.get(f), 1) for f in FACTORS],
            *[number(r.metrics.get(m)) for m in EXPORT_METRICS], ", ".join(r.flags),
        ])
    return buffer.getvalue()


@dataclass
class StockDetail:
    run_id: int
    key: str
    entry: store.StartListEntry | None
    evaluation: store.EvaluationRow
    score: store.ScoreRow | None
    rankings: dict[str, store.RankingRow]
    ranked_counts: dict[str, int]
    history: PriceHistory | None
    dividends: DividendHistory | None
    as_of: date | None


def stock_detail(run_id: int, key: str, config: ScannerConfig,
                 db_path: Path | None = None) -> StockDetail | None:
    """Everything the detail page shows for one stock of a run (from stored data only)."""
    evaluation = store.get_evaluation(run_id, key, db_path)
    if evaluation is None:
        return None
    ensure_scored(run_id, config, db_path)
    entry = next((e for e in store.get_start_list(run_id, db_path) if e.yahoo_ticker == key),
                 None)
    run = store.get_run(run_id, db_path)
    as_of = run.started_at.date() if run else None
    raw_id = store.raw_ids_for_run(run_id, db_path).get((key, "history"))
    history = None
    dividends = None
    if raw_id is not None:
        history = PriceHistory.from_payload(store.load_raw(raw_id, db_path))
        if as_of is not None:
            dividends = analyse(history.dividends, as_of, config.dividend)
    return StockDetail(
        run_id=run_id, key=key, entry=entry, evaluation=evaluation,
        score=store.get_scores(run_id, db_path).get(key),
        rankings=store.get_stock_rankings(run_id, key, db_path),
        ranked_counts=store.ranked_counts(run_id, db_path),
        history=history, dividends=dividends, as_of=as_of,
    )
