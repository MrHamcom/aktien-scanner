"""Scoring: percentile ranks, peer-group fallback, factor scores and profiles.

The small example company set is computed by hand (see the comments), so a change in the
scoring rules shows up as a failing test with the expected numbers right next to it.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from scanner.config import ScannerConfig, load_config
from scanner.core import store
from scanner.core.scoring import (
    LEVEL_ALL,
    LEVEL_FALLBACK,
    LEVEL_PRIMARY,
    percentile,
    rank_profile,
    region_check,
    score_run,
    score_stocks,
)
from scanner.paths import PROJECT_ROOT

BASE: dict[str, float | None] = {
    "earnings_yield": 0.05, "fcf_yield": 0.05, "roic": 0.1, "piotroski": 6.0,
    "net_debt_to_ebitda": 1.0, "momentum_12_1": 0.1, "sma200_distance": 0.0,
    "is_payer": 0.0, "dividend_yield": 0.0, "dividend_streak": 0.0, "dividend_growth": None,
    "payout_fcf": None, "fcf_eur": 1e9,
}


def _config(min_group: int = 2) -> ScannerConfig:
    config = load_config(PROJECT_ROOT / "config" / "scanner.yaml")
    ranking = config.ranking.model_copy(update={"min_peer_group_size": min_group})
    return config.model_copy(update={"ranking": ranking})


def _row(key: str, status: str = "rated", flags: list[str] | None = None,
         **metrics: float | None) -> store.EvaluationRow:
    return store.EvaluationRow(key=key, status=status, reason=None, detail=None, issues=[],
                               flags=flags or [], metrics={**BASE, **metrics})


def _entry(key: str, sector: str = "Industrials", region: str = "Europe",
           country: str = "Germany") -> store.StartListEntry:
    return store.StartListEntry(source_ticker=key, yahoo_ticker=key, name=f"{key} AG",
                                sector=sector, country=country, region=region, exchange="X",
                                currency="EUR", weight=0.1, status="included")


def _payer(yield_: float, streak: float, growth: float | None,
           payout: float | None) -> dict[str, float | None]:
    return {"is_payer": 1.0, "dividend_yield": yield_, "dividend_streak": streak,
            "dividend_growth": growth, "payout_fcf": payout}


def _example() -> list[store.EvaluationRow]:
    """Four stocks of one peer group. A is best in every value/quality/momentum metric,
    then D, B, C. C pays no dividend; D pays out of negative free cash flow."""
    return [
        _row("A", flags=["altman_z_low"], earnings_yield=0.10, fcf_yield=0.08, roic=0.20,
             piotroski=8, net_debt_to_ebitda=-0.5, momentum_12_1=0.30, sma200_distance=0.10,
             **_payer(0.04, 10, 0.05, 0.5)),
        _row("B", flags=["dividend_cut"], earnings_yield=0.05, fcf_yield=0.04, roic=0.10,
             piotroski=6, net_debt_to_ebitda=1.0, momentum_12_1=0.10, sma200_distance=0.0,
             **_payer(0.02, 6, 0.02, 0.8)),
        _row("C", earnings_yield=0.02, fcf_yield=0.01, roic=0.05, piotroski=4,
             net_debt_to_ebitda=3.0, momentum_12_1=-0.10, sma200_distance=-0.10),
        _row("D", earnings_yield=0.08, fcf_yield=0.06, roic=0.15, piotroski=7,
             net_debt_to_ebitda=0.5, momentum_12_1=0.20, sma200_distance=0.05, fcf_eur=-1e8,
             **_payer(0.03, 2, None, None)),
        _row("X", status="liquidity"),  # not rated -> not scored
    ]


def _entries(keys: str = "ABCDX") -> dict[str, store.StartListEntry]:
    return {k: _entry(k) for k in keys}


# --- percentile -----------------------------------------------------------------------------

def test_percentile_mid_rank() -> None:
    ordered = [1.0, 2.0, 3.0, 4.0]
    assert percentile(1.0, ordered) == pytest.approx(12.5)
    assert percentile(4.0, ordered) == pytest.approx(87.5)
    assert percentile(2.0, [1.0, 2.0, 2.0, 3.0]) == pytest.approx(50.0)  # ties share the rank
    assert percentile(7.0, [7.0]) == pytest.approx(50.0)
    assert percentile(math.inf, [1.0, math.inf]) == pytest.approx(75.0)


# --- factor scores (hand-computed) ------------------------------------------------------------

def test_factor_scores_by_hand() -> None:
    stocks = {s.key: s for s in score_stocks(_example(), _entries(), _config())}
    assert set(stocks) == {"A", "B", "C", "D"}
    # value, quality, momentum: order C < B < D < A in every metric of 4 -> 12.5/37.5/62.5/87.5
    # (net debt/EBITDA: lower is better, A has the lowest -> inverted to 87.5)
    for key, expected in {"A": 87.5, "D": 62.5, "B": 37.5, "C": 12.5}.items():
        for factor in ("value", "quality", "momentum"):
            assert stocks[key].factors[factor] == pytest.approx(expected), (key, factor)
    # dividend among payers A, B, D only:
    #   yield     B .02 / D .03 / A .04          -> 16.67 / 50 / 83.33
    #   streak    D 2 / B 6 / A 10               -> 16.67 / 50 / 83.33
    #   growth    B .02 / A .05 (D missing)      -> 25 / 75
    #   payout    A .5 / B .8 / D negative FCF   -> lower is better: 83.33 / 50 / 16.67
    assert stocks["A"].factors["dividend"] == pytest.approx((250 / 3 * 3 + 75) / 4)  # 81.25
    assert stocks["B"].factors["dividend"] == pytest.approx((50 / 3 + 50 + 25 + 50) / 4)
    assert stocks["D"].factors["dividend"] == pytest.approx((50 + 50 / 3 + 50 / 3) / 3)
    assert stocks["C"].factors["dividend"] is None
    assert stocks["D"].metrics["payout_fcf"].value is None  # stored as "not computable"
    assert stocks["D"].metrics["payout_fcf"].percentile == pytest.approx(50 / 3)
    assert stocks["D"].metrics["dividend_growth"].percentile is None


def test_overall_profile_redistributes_for_non_payers() -> None:
    config = _config()
    stocks = score_stocks(_example(), _entries(), config)
    ranked = rank_profile(stocks, "overall", config.profiles["overall"], config)
    by_key = {r.key: r for r in ranked}
    # A: .3*87.5 + .25*87.5 + .25*87.5 + .2*81.25 = 86.25
    assert by_key["A"].score == pytest.approx(86.25)
    # D: .8*62.5 + .2*27.78 = 55.56 ; B: .8*37.5 + .2*35.42 = 37.08
    assert by_key["D"].score == pytest.approx(50 + 0.2 * (50 + 100 / 3) / 3)
    assert by_key["B"].score == pytest.approx(30 + 0.2 * (50 / 3 + 125) / 4)
    # C pays nothing: dividend weight redistributed -> plain mean of 12.5
    assert by_key["C"].score == pytest.approx(12.5)
    assert by_key["C"].weights == pytest.approx({"value": 0.375, "quality": 0.3125,
                                                 "momentum": 0.3125})
    assert [r.key for r in ranked] == ["A", "D", "B", "C"]
    assert [r.rank for r in ranked] == [1, 2, 3, 4]
    assert sum(by_key["A"].weights.values()) == pytest.approx(1.0)


def test_dividend_profile_filters() -> None:
    config = _config()
    stocks = score_stocks(_example(), _entries(), config)
    ranked = rank_profile(stocks, "dividend", config.profiles["dividend"], config)
    by_key = {r.key: r for r in ranked}
    assert by_key["C"].excluded == "non_payer"
    assert by_key["D"].excluded == "streak_short"          # 2 < 5 years without a cut
    assert by_key["B"].excluded == "dividend_trap"         # flag dividend_cut
    assert by_key["B"].detail == "dividend_cut"
    assert by_key["A"].rank == 1                           # altman_z_low is no dividend trap
    # decision 11: dividend metrics compared only among profile members -> A alone scores 50
    # in each; .2*87.5 + .3*87.5 + .1*87.5 + .4*50 = 72.5
    assert by_key["A"].factors["dividend"] == pytest.approx(50.0)
    assert by_key["A"].metrics["dividend_streak"].group_size == 1
    assert by_key["A"].score == pytest.approx(72.5)
    assert [r.key for r in ranked if r.rank] == ["A"]
    # compared with all payers (A, B, D) instead, A had 81.25 -> .4*81.25 + 52.5 = 85.0
    all_payers = config.profiles["dividend"].model_copy(update={"dividend_peers": "all_payers"})
    old = {r.key: r for r in rank_profile(stocks, "dividend", all_payers, config)}
    assert old["A"].score == pytest.approx(85.0)
    assert old["A"].metrics == {}


def test_lowest_option_scores_non_payers_zero() -> None:
    config = _config()
    profile = config.profiles["overall"].model_copy(update={"non_payer_dividend": "lowest"})
    stocks = score_stocks(_example(), _entries(), config)
    by_key = {r.key: r for r in rank_profile(stocks, "overall", profile, config)}
    assert by_key["C"].score == pytest.approx(0.8 * 12.5)


# --- peer groups ----------------------------------------------------------------------------

def test_peer_group_fallback_levels() -> None:
    rows, entries = [], {}
    for i in range(12):  # 12 in IT x North America -> own group (min 10)
        key = f"US{i}"
        rows.append(_row(key, earnings_yield=0.01 * i))
        entries[key] = _entry(key, "Information Technology", "North America", "United States")
    for i in range(3):   # 3 in IT x Europe -> too small, sector worldwide (15)
        key = f"EU{i}"
        rows.append(_row(key, earnings_yield=0.01 * i))
        entries[key] = _entry(key, "Information Technology", "Europe")
    for i in range(2):   # sector with only 2 stocks -> all rated stocks (17)
        key = f"UT{i}"
        rows.append(_row(key, earnings_yield=0.01 * i))
        entries[key] = _entry(key, "Utilities", "Europe")
    stocks = {s.key: s for s in score_stocks(rows, entries, _config(min_group=10))}
    ey = {k: s.metrics["earnings_yield"] for k, s in stocks.items()}
    assert (ey["US0"].level, ey["US0"].group_size) == (LEVEL_PRIMARY, 12)
    assert (ey["EU1"].level, ey["EU1"].group_size) == (LEVEL_FALLBACK, 15)
    assert (ey["UT0"].level, ey["UT0"].group_size) == (LEVEL_ALL, 17)
    assert stocks["US0"].peer_level == LEVEL_PRIMARY
    assert ey["US11"].percentile == pytest.approx(100 * 11.5 / 12)


def test_dividend_metrics_ranked_among_payers_only() -> None:
    rows = [_row(f"N{i}") for i in range(5)] + [
        _row("P1", **_payer(0.02, 5, 0.01, 0.5)), _row("P2", **_payer(0.04, 5, 0.01, 0.5)),
    ]
    stocks = {s.key: s for s in score_stocks(rows, {r.key: _entry(r.key) for r in rows},
                                             _config())}
    assert stocks["P2"].metrics["dividend_yield"].percentile == pytest.approx(75.0)
    assert stocks["P2"].metrics["dividend_yield"].group_size == 2
    assert stocks["N0"].metrics["dividend_yield"].percentile is None


# --- storage and reproducibility --------------------------------------------------------------

def _stored_run(db: Path) -> int:
    run_id = store.start_run(1, "full", db)
    store.save_start_list(run_id, list(_entries().values()), db)
    store.save_evaluations(run_id, _example(), db)
    return run_id


def test_score_run_stores_and_is_reproducible(tmp_path: Path) -> None:
    db = tmp_path / "scanner.sqlite3"
    run_id = _stored_run(db)
    config = _config()
    summary = score_run(run_id, config, db)
    assert summary.scored == 4
    assert summary.profiles == {"overall": 4, "dividend": 1}
    first = store.get_rankings(run_id, None, db)
    score_run(run_id, config, db)
    assert store.get_rankings(run_id, None, db) == first   # same snapshot -> same ranking
    overall = [r for r in first if r.profile == "overall"]
    assert [r.key for r in overall] == ["A", "D", "B", "C"]
    scores = store.get_scores(run_id, db)
    assert scores["A"].factors["value"] == pytest.approx(87.5)
    assert scores["A"].metrics["earnings_yield"][2] == LEVEL_PRIMARY
    info = store.get_scoring_info(run_id, db)
    assert info is not None and info.config_version == config.config_version


def test_ties_are_broken_by_ticker() -> None:
    config = _config()
    rows = [_row(k) for k in ("ZZ", "AA", "MM")]  # identical metrics
    stocks = score_stocks(rows, {r.key: _entry(r.key) for r in rows}, config)
    ranked = rank_profile(stocks, "overall", config.profiles["overall"], config)
    assert [r.key for r in ranked] == ["AA", "MM", "ZZ"]


def test_region_check_counts_top() -> None:
    rows = [store.RankingRow("overall", k, i + 1, 90 - i, {}, None, None)
            for i, k in enumerate(["E1", "E2", "U1", "U2", "U3", "U4"])]
    shares = {s.region: s for s in region_check(
        rows, {"E1": "Europe", "E2": "Europe", "U1": "NA", "U2": "NA", "U3": "NA", "U4": "NA"},
        top_n=2)}
    assert (shares["Europe"].top, shares["Europe"].universe) == (2, 2)
    assert (shares["NA"].top, shares["NA"].universe) == (0, 4)


def test_report_ranking_and_csv(tmp_path: Path) -> None:
    from scanner.core import report

    db = tmp_path / "scanner.sqlite3"
    run_id = _stored_run(db)
    config = _config()
    assert report.ensure_scored(run_id, config, db)          # scores a run without ranking
    rows = report.ranking(run_id, "overall", db)
    assert [r.key for r in rows] == ["A", "D", "B", "C"]
    assert rows[0].name == "A AG" and rows[0].factors["value"] == pytest.approx(87.5)
    assert len(report.ranking(run_id, "dividend", db, include_excluded=True)) == 4
    text = report.to_csv(rows, "Gesamt", run_id)
    lines = text.lstrip("﻿").splitlines()
    assert lines[0].startswith("Lauf;Profil;Rang;Ticker")
    assert lines[1].split(";")[2:5] == ["1", "A", "A AG"]
    assert "86,2" in lines[1]                                  # score with decimal comma
    detail = report.stock_detail(run_id, "A", config, db)
    assert detail is not None and detail.rankings["dividend"].rank == 1
    assert detail.ranked_counts == {"overall": 4, "dividend": 1}
    assert report.stock_detail(run_id, "nope", config, db) is None


def test_selection_effect_removed_for_dividend_profile() -> None:
    """Two regions: in EM only the eligible payer has a long streak, in NA all payers do.
    Compared with all payers, the EM payer looks far better; among eligible stocks both
    regions are judged by the same standard (decision 11)."""
    config = _config(min_group=2)
    rows, entries = [], {}
    for i, streak in enumerate([1, 1, 2, 8]):          # EM: one reliable payer
        key = f"EM{i}"
        rows.append(_row(key, **_payer(0.03, streak, 0.02, 0.5)))
        entries[key] = _entry(key, region="Emerging Markets", country="China")
    for i, streak in enumerate([8, 10, 12, 14]):       # NA: all reliable payers
        key = f"NA{i}"
        rows.append(_row(key, **_payer(0.03, streak, 0.02, 0.5)))
        entries[key] = _entry(key, region="North America", country="United States")
    stocks = score_stocks(rows, entries, config)
    em3 = next(s for s in stocks if s.key == "EM3")
    na0 = next(s for s in stocks if s.key == "NA0")
    assert em3.metrics["dividend_streak"].percentile == pytest.approx(87.5)  # vs. all payers
    assert na0.metrics["dividend_streak"].percentile == pytest.approx(12.5)
    by_key = {r.key: r for r in rank_profile(stocks, "dividend", config.profiles["dividend"],
                                             config)}
    # among eligible stocks EM3 (8 years) is alone in its region -> fallback to the sector
    # (streaks 8, 8, 10, 12, 14): 8 years is now the bottom, as for NA0 in its region
    assert by_key["EM3"].metrics["dividend_streak"].percentile == pytest.approx(20.0)
    assert by_key["EM3"].metrics["dividend_streak"].level == LEVEL_FALLBACK
    assert by_key["NA0"].metrics["dividend_streak"].percentile == pytest.approx(12.5)
