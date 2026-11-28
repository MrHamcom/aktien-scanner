"""Ranking per profile: factor scores as bars, warning flags, filters, search, CSV export."""

from __future__ import annotations

from urllib.parse import quote

from nicegui import ui

from scanner.config import FACTORS, ScannerConfig
from scanner.core import report, store
from scanner.core.scoring import region_check
from scanner.ui import format as fmt
from scanner.ui.labels import FACTOR_LABELS, FLAG_TEXT, WARNING_FLAGS
from scanner.ui.layout import empty_state, page_title

CSS = """
.as-barwrap { position: relative; height: 18px; min-width: 64px; border-radius: 9px;
  background: rgba(59, 91, 219, .10); overflow: hidden; }
.body--dark .as-barwrap { background: rgba(145, 167, 255, .14); }
.as-bar { position: absolute; inset: 0 auto 0 0; border-radius: 9px;
  background: linear-gradient(90deg, #748ffc, #3b5bdb); }
.body--dark .as-bar { background: linear-gradient(90deg, #5c7cfa, #91a7ff); }
.as-barnum { position: relative; z-index: 1; font-size: 11px; font-weight: 600;
  padding-left: 8px; line-height: 18px; }
.as-ranking tbody tr { cursor: pointer; }
.as-ranking th { font-weight: 600; }
"""

FLAG_FILTERS = {
    "all": "alle Aktien",
    "no_warning": "ohne Warnhinweise",
    "warning": "nur mit Warnhinweisen",
}

BAR_SLOT = """
<q-td :props="props">
  <div v-if="props.value !== null" class="as-barwrap">
    <div class="as-bar" :style="{width: props.value + '%'}"></div>
    <span class="as-barnum">{{ props.value }}</span>
  </div>
  <span v-else class="as-muted">–</span>
</q-td>
"""
NAME_SLOT = """
<q-td :props="props">
  <div class="font-medium leading-tight">{{ props.row.name }}</div>
  <div class="text-xs as-muted">{{ props.row.sub }}</div>
</q-td>
"""
FLAG_SLOT = """
<q-td :props="props">
  <q-icon v-if="props.row.warnings.length" name="warning" color="warning" size="20px">
    <q-tooltip>{{ props.row.warnings.join(' · ') }}</q-tooltip>
  </q-icon>
  <q-icon v-if="props.row.notes.length" name="info" color="grey-6" size="18px" class="q-ml-xs">
    <q-tooltip>{{ props.row.notes.join(' · ') }}</q-tooltip>
  </q-icon>
</q-td>
"""
SCORE_SLOT = """
<q-td :props="props"><span class="text-base font-semibold">
  {{ props.value === null ? '–' : props.value.toFixed(1).replace('.', ',') }}
</span></q-td>
"""


def _columns() -> list[dict]:
    columns = [
        {"name": "rank", "label": "Rang", "field": "rank", "sortable": True, "align": "right"},
        {"name": "name", "label": "Unternehmen", "field": "name", "sortable": True,
         "align": "left"},
        {"name": "sector", "label": "Sektor", "field": "sector", "sortable": True,
         "align": "left"},
        {"name": "score", "label": "Score", "field": "score", "sortable": True, "align": "right"},
    ]
    columns += [{"name": f, "label": FACTOR_LABELS[f], "field": f, "sortable": True,
                 "align": "left"} for f in FACTORS]
    columns.append({"name": "flags", "label": "", "field": "flags", "align": "left"})
    return columns


def _row(stock: report.RankedStock) -> dict:
    def rounded(value: float | None) -> int | None:
        return None if value is None else round(value)

    return {
        "id": stock.key, "key": stock.key, "rank": stock.rank, "name": stock.name,
        "country": stock.country, "region": stock.region, "sector": stock.sector,
        "sub": " · ".join(dict.fromkeys(p for p in (stock.key, stock.country, stock.region) if p)),
        "score": None if stock.score is None else round(stock.score, 1),
        **{f: rounded(stock.factors.get(f)) for f in FACTORS},
        "flags": len(stock.flags),
        "warnings": [FLAG_TEXT.get(f, f) for f in stock.flags if f in WARNING_FLAGS],
        "notes": [FLAG_TEXT.get(f, f) for f in stock.flags if f not in WARNING_FLAGS],
    }


def _run_options(runs: list[int]) -> dict[int, str]:
    options = {}
    for run_id in runs:
        run = store.get_run(run_id)
        options[run_id] = f"Lauf {run_id}" + (f" · {fmt.timestamp(run.started_at)}" if run else "")
    return options


def render(config: ScannerConfig, run_id: int | None = None, profile: str | None = None) -> None:
    ui.add_css(CSS)
    page_title("Rangliste", "Beste Kandidaten je Profil, mit Faktor-Scores und Warnhinweisen")
    runs = store.evaluated_runs()
    if not runs:
        empty_state(
            "leaderboard",
            "Noch keine Rangliste",
            "Sobald ein Lauf durchgelaufen und bewertet ist, erscheinen hier die Ranglisten "
            "„Gesamt“ und „Dividende“ – mit Filtern nach Region, Sektor und Warnhinweisen.",
        )
        return
    selected_run = run_id if run_id in runs else runs[0]
    if not report.ensure_scored(selected_run, config):
        empty_state("leaderboard", "Lauf nicht bewertet", "Dieser Lauf hat keine Bewertung.")
        return
    profile_key = profile if profile in config.profiles else next(iter(config.profiles))
    state: dict = {"profile": profile_key, "search": "", "regions": [], "sectors": [],
                   "flags": "all"}
    data: dict[str, list[report.RankedStock]] = {}

    def stocks() -> list[report.RankedStock]:
        if state["profile"] not in data:
            data[state["profile"]] = report.ranking(selected_run, state["profile"])
        return data[state["profile"]]

    def filtered() -> list[report.RankedStock]:
        term = state["search"].casefold().strip()
        result = []
        for s in stocks():
            if term and term not in s.name.casefold() and term not in s.key.casefold():
                continue
            if state["regions"] and s.region not in state["regions"]:
                continue
            if state["sectors"] and s.sector not in state["sectors"]:
                continue
            has_warning = any(f in WARNING_FLAGS for f in s.flags)
            if state["flags"] == "no_warning" and has_warning:
                continue
            if state["flags"] == "warning" and not has_warning:
                continue
            result.append(s)
        return result

    all_stocks = report.ranking(selected_run, profile_key)
    data[profile_key] = all_stocks
    regions = sorted({s.region for s in all_stocks if s.region})
    sectors = sorted({s.sector for s in all_stocks if s.sector})

    with ui.row().classes("w-full items-center gap-3"):
        toggle = ui.toggle({k: p.label for k, p in config.profiles.items()}, value=profile_key
                           ).props("unelevated rounded no-caps")
        ui.select(_run_options(runs), value=selected_run, label="Lauf",
                  on_change=lambda e: ui.navigate.to(
                      f"/rangliste?run={e.value}&profile={state['profile']}")
                  ).props("outlined dense").classes("w-60")
        ui.space()
        export = ui.button("CSV-Export", icon="download").props("outline no-caps")

    with ui.row().classes("w-full items-center gap-3"):
        search = ui.input(placeholder="Suche nach Name oder Ticker").props(
            "outlined dense clearable").classes("w-64")
        region_select = ui.select(regions, multiple=True, label="Region").props(
            "outlined dense use-chips clearable").classes("min-w-48")
        sector_select = ui.select(sectors, multiple=True, label="Sektor").props(
            "outlined dense use-chips clearable").classes("min-w-56")
        flag_select = ui.select(FLAG_FILTERS, value="all", label="Warnhinweise").props(
            "outlined dense").classes("w-56")

    summary = ui.label("").classes("text-sm as-muted")
    table = ui.table(columns=_columns(), rows=[], row_key="id",
                     pagination={"rowsPerPage": 50, "sortBy": "rank"}).classes(
        "as-card as-ranking w-full").props("flat")
    table.add_slot("body-cell-name", NAME_SLOT)
    table.add_slot("body-cell-score", SCORE_SLOT)
    table.add_slot("body-cell-flags", FLAG_SLOT)
    for factor in FACTORS:
        table.add_slot(f"body-cell-{factor}", BAR_SLOT)
    table.on("rowClick", lambda e: ui.navigate.to(
        f"/aktie/{quote(e.args[1]['key'], safe='')}?run={selected_run}&profile={state['profile']}"
    ))

    @ui.refreshable
    def region_card() -> None:
        top_n = config.report.top_n
        rankings = store.get_rankings(selected_run, state["profile"])
        region_of = {s.key: s.region for s in stocks()}
        shares = region_check(rankings, region_of, top_n)
        total = sum(s.universe for s in shares) or 1
        with ui.card().classes("as-card w-full p-6 gap-2"):
            ui.label(f"Regionen in den Top {top_n}").classes("text-lg font-medium")
            ui.label(
                "Vergleich mit dem Anteil der Region an allen Aktien dieser Rangliste. Ein "
                "deutlich höherer Anteil ist ein Prüfpunkt (Datenfehler oder echtes Signal?)."
            ).classes("text-sm as-muted")
            for share in shares:
                top_share = share.top / top_n
                base_share = share.universe / total
                striking = share.top >= 3 and top_share > 2 * base_share
                with ui.row().classes("w-full items-center no-wrap gap-3"):
                    ui.label(share.region).classes("w-48 shrink-0")
                    with ui.column().classes("flex-1 gap-1"):
                        ui.linear_progress(value=top_share, show_value=False).props(
                            f"rounded size=10px color={'warning' if striking else 'primary'}")
                        ui.linear_progress(value=base_share, show_value=False).props(
                            "rounded size=4px color=grey-5")
                    ui.label(f"{share.top} von {top_n} · {fmt.percent(top_share)} "
                             f"(alle: {fmt.percent(base_share)})").classes(
                        "w-56 text-right text-sm" + (" text-warning font-medium" if striking
                                                     else ""))
            ui.label("Dicker Balken: Anteil in der Top-Liste · dünner Balken: Anteil an allen"
                     ).classes("text-xs as-muted")

    def refresh() -> None:
        rows = filtered()
        table.rows = [_row(s) for s in rows]
        table.update()
        profile_label = config.profiles[state["profile"]].label
        summary.set_text(
            f"{len(rows)} von {len(stocks())} Aktien im Profil „{profile_label}“ · Lauf "
            f"{selected_run} · Perzentile je Sektor × Region (0–100, höher = besser) · Zeile "
            "anklicken für Details"
        )

    def on_profile(e) -> None:
        state["profile"] = e.value
        refresh()
        region_card.refresh()

    def bind(element, name: str, transform=lambda v: v) -> None:
        def handler(e) -> None:
            state[name] = transform(e.value)
            refresh()
        element.on_value_change(handler)

    toggle.on_value_change(on_profile)
    bind(search, "search", lambda v: v or "")
    bind(region_select, "regions", lambda v: list(v or []))
    bind(sector_select, "sectors", lambda v: list(v or []))
    bind(flag_select, "flags", lambda v: v or "all")

    def download() -> None:
        label = config.profiles[state["profile"]].label
        content = report.to_csv(filtered(), label, selected_run)
        ui.download.content(content.encode("utf-8"),
                            f"rangliste-{state['profile']}-lauf{selected_run}.csv",
                            "text/csv")

    export.on_click(download)
    refresh()
    region_card()
    ui.label(
        "Entwicklungsdaten, keine Anlageberatung. Die Rangliste zeigt, wie gut eine Aktie die "
        "Regeln des Profils erfüllt – nicht, ob sie steigen wird."
    ).classes("text-xs as-muted")
