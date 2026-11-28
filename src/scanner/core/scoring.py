"""Scoring: percentile ranks within peer groups, factor scores and the two profiles.

Rules (concept, sections 3–5; all parameters in config/scanner.yaml):
- Each metric is ranked as a percentile (0–100, higher = better) within sector x region.
  If that group has fewer than `min_peer_group_size` stocks with a value for the metric, the
  sector worldwide is used instead, and as a last resort all rated stocks. The level used is
  stored per metric and shown in the UI.
- Dividend metrics are ranked among dividend payers only. A payer with negative free cash flow
  has no payout ratio; it is ranked as the worst payout ratio (dividend not covered by FCF).
- Factor score = mean of the percentiles of its metrics that have a value.
- Profile score = weighted mean of the factor scores. Non-payers: depending on the profile the
  dividend weight is redistributed to the other factors, scored as 0, or the stock is left out.
- The profile "Dividende" only contains payers with a long enough streak without a cut and,
  if configured, no dividend trap flag.

The result is deterministic: the same evaluation gives the same ranking (ties by ticker).
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from scanner.config import FACTORS, Profile, ScannerConfig
from scanner.core import store
from scanner.core.validate import RATED

LEVEL_PRIMARY = "sector_region"
LEVEL_FALLBACK = "sector"
LEVEL_ALL = "all"
LEVEL_LABELS = {
    LEVEL_PRIMARY: "Sektor × Region",
    LEVEL_FALLBACK: "Sektor weltweit",
    LEVEL_ALL: "alle bewerteten Aktien",
}

# Reasons why a rated stock is not part of a profile
NOT_IN_PROFILE = {
    "non_payer": "zahlt keine Dividende",
    "streak_short": "zu wenige Jahre ohne Dividendenkürzung",
    "dividend_trap": "Dividendenfalle",
    "factor_missing": "Faktor nicht berechenbar",
}


@dataclass(frozen=True)
class MetricRank:
    value: float | None
    percentile: float | None  # 0..100, higher = better (direction already applied)
    level: str | None = None  # peer group used, see LEVEL_LABELS
    group_size: int = 0


@dataclass
class StockScore:
    key: str
    name: str
    country: str
    region: str
    sector: str
    is_payer: bool
    dividend_streak: float = 0.0  # years without a cut (needed for the dividend profile filter)
    flags: list[str] = field(default_factory=list)
    metrics: dict[str, MetricRank] = field(default_factory=dict)
    factors: dict[str, float | None] = field(default_factory=dict)

    @property
    def peer_level(self) -> str | None:
        """Peer group level used for most metrics (shown as 'Vergleichsgruppe')."""
        levels = Counter(m.level for m in self.metrics.values() if m.level)
        return levels.most_common(1)[0][0] if levels else None


@dataclass(frozen=True)
class ProfileResult:
    profile: str
    key: str
    rank: int | None
    score: float | None
    weights: dict[str, float]  # effective weights used, summing to 1 (empty if excluded)
    excluded: str | None = None  # reason code from NOT_IN_PROFILE
    detail: str = ""


@dataclass
class ScoringSummary:
    run_id: int
    scored: int
    profiles: dict[str, int]  # profile -> number of ranked stocks


def percentile(value: float, ordered: list[float]) -> float:
    """Mid-rank percentile of `value` in the sorted population (ties share the average rank).
    A single member scores 50; the best of n scores 100 - 50/n."""
    n = len(ordered)
    below = bisect_left(ordered, value)
    equal = bisect_right(ordered, value) - below
    return 100.0 * (below + 0.5 * equal) / n


def _metric_value(metric: str, metrics: dict[str, float | None], is_payer: bool,
                  dividend_metrics: set[str]) -> float | None:
    if metric in dividend_metrics and not is_payer:
        return None
    raw = metrics.get(metric)
    if metric == "payout_fcf" and raw is None and is_payer:
        fcf = metrics.get("fcf_eur")
        if fcf is not None and fcf <= 0:
            return math.inf  # dividend paid out of negative free cash flow: worst payout
    if raw is None or (isinstance(raw, float) and math.isnan(raw)):
        return None
    return float(raw)


def score_stocks(
    rows: list[store.EvaluationRow],
    entries: dict[str, store.StartListEntry],
    config: ScannerConfig,
) -> list[StockScore]:
    """Percentile ranks and factor scores for every rated stock."""
    ranking = config.ranking
    dividend_metrics = set(ranking.factors["dividend"])
    stocks: list[StockScore] = []
    values: dict[str, dict[str, float | None]] = {}
    for row in rows:
        if row.status != RATED:
            continue
        entry = entries.get(row.key)
        is_payer = bool(row.metrics.get("is_payer"))
        stock = StockScore(
            key=row.key,
            name=(entry.name if entry and entry.name else row.key),
            country=(entry.country or "") if entry else "",
            region=(entry.region or "") if entry else "",
            sector=(entry.sector or "") if entry else "",
            is_payer=is_payer, dividend_streak=float(row.metrics.get("dividend_streak") or 0),
            flags=list(row.flags),
        )
        stocks.append(stock)
        values[row.key] = {
            metric: _metric_value(metric, row.metrics, is_payer, dividend_metrics)
            for factor_metrics in ranking.factors.values() for metric in factor_metrics
        }

    def group_key(stock: StockScore, dims: list[str]) -> tuple[str, ...]:
        return tuple(getattr(stock, d) for d in dims)

    for factor_metrics in ranking.factors.values():
        for metric, direction in factor_metrics.items():
            primary: dict[tuple[str, ...], list[float]] = defaultdict(list)
            fallback: dict[tuple[str, ...], list[float]] = defaultdict(list)
            everyone: list[float] = []
            for stock in stocks:
                v = values[stock.key][metric]
                if v is None:
                    continue
                primary[group_key(stock, ranking.peer_group)].append(v)
                fallback[group_key(stock, ranking.fallback_peer_group)].append(v)
                everyone.append(v)
            for group in (*primary.values(), *fallback.values(), everyone):
                group.sort()
            for stock in stocks:
                v = values[stock.key][metric]
                if v is None:
                    stock.metrics[metric] = MetricRank(value=None, percentile=None)
                    continue
                candidates = (
                    (LEVEL_PRIMARY, primary[group_key(stock, ranking.peer_group)]),
                    (LEVEL_FALLBACK, fallback[group_key(stock, ranking.fallback_peer_group)]),
                )
                level, ordered = LEVEL_ALL, everyone
                for name, group in candidates:
                    if len(group) >= ranking.min_peer_group_size:
                        level, ordered = name, group
                        break
                p = percentile(v, ordered)
                if direction == "lower":
                    p = 100.0 - p
                stored = None if math.isinf(v) else v
                stock.metrics[metric] = MetricRank(stored, p, level, len(ordered))

    for stock in stocks:
        for factor, factor_metrics in ranking.factors.items():
            ps = [stock.metrics[m].percentile for m in factor_metrics
                  if stock.metrics[m].percentile is not None]
            stock.factors[factor] = sum(ps) / len(ps) if ps else None
    return stocks


def rank_profile(
    stocks: list[StockScore],
    profile_key: str,
    profile: Profile,
    config: ScannerConfig,
) -> list[ProfileResult]:
    """Ranked list for one profile; stocks outside the profile carry the reason."""
    trap_flags = set(config.ranking.dividend_trap_flags)
    total = sum(profile.weights.values())
    scored: list[tuple[float, str, dict[str, float]]] = []
    excluded: list[ProfileResult] = []

    def leave_out(stock: StockScore, reason: str, detail: str = "") -> None:
        excluded.append(ProfileResult(profile_key, stock.key, None, None, {}, reason, detail))

    for stock in stocks:
        if profile.non_payer_dividend == "exclude" and not stock.is_payer:
            leave_out(stock, "non_payer")
            continue
        if stock.dividend_streak < profile.min_years_without_cut:
            leave_out(stock, "streak_short", f"{stock.dividend_streak:.0f} Jahre")
            continue
        if profile.exclude_dividend_traps:
            traps = [f for f in stock.flags if f in trap_flags]
            if traps:
                leave_out(stock, "dividend_trap", ", ".join(traps))
                continue
        factors = dict(stock.factors)
        if factors.get("dividend") is None and not stock.is_payer:
            if profile.non_payer_dividend == "lowest":
                factors["dividend"] = 0.0
        missing = [f for f in FACTORS if factors.get(f) is None
                   and not (f == "dividend" and not stock.is_payer
                            and profile.non_payer_dividend == "redistribute")]
        if missing:
            leave_out(stock, "factor_missing", ", ".join(missing))
            continue
        used = {f: profile.weights[f] for f in FACTORS if factors.get(f) is not None}
        weight_sum = sum(used.values()) or total
        weights = {f: w / weight_sum for f, w in used.items()}
        score = sum(weights[f] * float(factors[f]) for f in weights)  # type: ignore[arg-type]
        scored.append((score, stock.key, weights))

    scored.sort(key=lambda item: (-round(item[0], 9), item[1]))
    ranked = [ProfileResult(profile_key, key, i + 1, score, weights)
              for i, (score, key, weights) in enumerate(scored)]
    return ranked + sorted(excluded, key=lambda r: r.key)


def score_run(run_id: int, config: ScannerConfig, db_path: Path | None = None) -> ScoringSummary:
    """Score an evaluated run and store factor scores and both rankings."""
    rows = store.get_evaluations(run_id, db_path)
    if not rows:
        raise ValueError(f"Lauf {run_id} ist noch nicht bewertet")
    entries = {e.yahoo_ticker: e for e in store.get_start_list(run_id, db_path) if e.yahoo_ticker}
    stocks = score_stocks(rows, entries, config)
    results: list[ProfileResult] = []
    counts: dict[str, int] = {}
    for key, profile in config.profiles.items():
        ranked = rank_profile(stocks, key, profile, config)
        counts[key] = sum(r.rank is not None for r in ranked)
        results.extend(ranked)
    store.save_scores(run_id, config.config_version, [
        store.ScoreRow(
            key=s.key, factors=s.factors,
            metrics={m: (r.value, r.percentile, r.level, r.group_size)
                     for m, r in s.metrics.items()},
        )
        for s in stocks
    ], [
        store.RankingRow(profile=r.profile, key=r.key, rank=r.rank, score=r.score,
                         weights=r.weights, excluded=r.excluded, detail=r.detail)
        for r in results
    ], db_path)
    return ScoringSummary(run_id=run_id, scored=len(stocks), profiles=counts)


@dataclass(frozen=True)
class RegionShare:
    region: str
    universe: int
    top: int

    def share(self, total: int, count: int) -> float:
        return count / total if total else 0.0


def region_check(ranking: list[store.RankingRow], region_of: dict[str, str],
                 top_n: int) -> list[RegionShare]:
    """Regions in the top N compared with their share among all ranked stocks of the profile."""
    ranked = sorted((r for r in ranking if r.rank is not None), key=lambda r: r.rank or 0)
    universe = Counter(region_of.get(r.key, "ohne Region") for r in ranked)
    top = Counter(region_of.get(r.key, "ohne Region") for r in ranked[:top_n])
    return sorted((RegionShare(region, universe[region], top[region]) for region in universe),
                  key=lambda s: (-s.top, -s.universe, s.region))
