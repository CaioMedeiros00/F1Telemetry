"""F1 performance analysis dashboard (Plotly Dash).

Start the API first, then:  uv run python dashboard/app.py   →  http://127.0.0.1:8050
"""

import os

from dash import Dash, Input, Output, State, ctx, dash_table, dcc, html, no_update

import api_client as api
import charts
import theme

app = Dash(__name__, title="F1 Performance Analysis", suppress_callback_exceptions=True)
server = app.server

TABLE_STYLE = {
    "style_table": {"overflowX": "auto"},
    "style_header": {
        "backgroundColor": theme.SURFACE,
        "color": theme.MUTED,
        "fontWeight": 600,
        "border": "none",
        "borderBottom": f"1px solid {theme.AXIS}",
    },
    "style_cell": {
        "backgroundColor": theme.SURFACE,
        "color": theme.INK_2,
        "border": "none",
        "borderBottom": f"1px solid {theme.GRID}",
        "fontFamily": theme.FONT,
        "fontSize": 13,
        "padding": "6px 10px",
        "textAlign": "left",
        "fontVariantNumeric": "tabular-nums",
    },
}
GRAPH_CONFIG = {"displaylogo": False, "modeBarButtonsToRemove": ["lasso2d", "select2d"]}

# Corner metrics shown in the corner detail card: (field, label, unit, decimals).
CORNER_ROWS = [
    ("section_time_s", "Section time", "s", 3),
    ("approach_speed_kmh", "Approach speed", "km/h", 1),
    ("entry_speed_kmh", "Entry speed (50 m before apex)", "km/h", 1),
    ("apex_speed_kmh", "Apex speed", "km/h", 1),
    ("exit_speed_kmh", "Exit speed (100 m after apex)", "km/h", 1),
    ("end_speed_kmh", "Speed at section end", "km/h", 1),
    ("brake_to_apex_m", "Braking starts before apex", "m", 0),
    ("braking_time_s", "Time on the brake", "s", 2),
    ("max_decel_ms2", "Peak deceleration", "m/s²", 1),
    ("throttle_pickup_m", "Throttle pickup after apex", "m", 0),
    ("full_throttle_m", "Full throttle after apex", "m", 0),
    ("exit_accel_ms2", "Exit acceleration", "m/s²", 1),
    ("mean_throttle_pct", "Mean throttle", "%", 0),
    ("min_gear", "Lowest gear", "", 0),
]


def card(title, *children, subtitle: str | None = None, card_id: str | None = None):
    header = [html.H3(title) if isinstance(title, str) else title]
    if subtitle:
        header.append(html.P(subtitle, className="card-subtitle"))
    props = {"id": card_id} if card_id else {}
    return html.Div(
        [html.Div(header, className="card-header"), *children], className="card", **props
    )


def tile(label: str, value: str, detail: str = "") -> html.Div:
    return html.Div(
        [
            html.Span(label, className="tile-label"),
            html.Span(value, className="tile-value"),
            html.Span(detail, className="tile-detail"),
        ],
        className="tile",
    )


def table(table_id: str, **kwargs) -> dash_table.DataTable:
    return dash_table.DataTable(id=table_id, **TABLE_STYLE, **kwargs)


def tab(label: str, value: str) -> dcc.Tab:
    return dcc.Tab(label=label, value=value, className="tab", selected_className="tab--selected")


def lap_picker(letter: str) -> html.Div:
    key = letter.lower()
    return html.Div(
        [
            html.Span(letter, className=f"chip chip-{key}"),
            dcc.Dropdown(id=f"driver-{key}", clearable=False, className="dropdown"),
            dcc.Dropdown(id=f"lap-{key}", clearable=False, className="dropdown"),
        ],
        className="lap-picker",
    )


overview_panel = html.Div(
    [
        html.Div(id="tiles", className="tiles"),
        html.Div(
            [
                card(
                    "Gap to fastest lap",
                    dcc.Graph(id="gap-chart", config=GRAPH_CONFIG),
                    subtitle="Best valid lap per driver",
                ),
                card("Classification", table("results-table", page_size=22)),
            ],
            className="grid-2",
        ),
        html.Div(
            [
                card(
                    "Theoretical best lap",
                    table("theory-table", page_size=22),
                    html.P(
                        "Best official sectors from different laps combined. Section-level "
                        "values are finer but biased optimistic by timing noise (±0.05 s per "
                        "boundary), so they indicate where time was left, not an achievable "
                        "lap.",
                        className="note",
                    ),
                    subtitle="Potential = best lap − best sectors combined",
                ),
                card(
                    "Potential from combining best sectors",
                    dcc.Graph(id="potential-chart", config=GRAPH_CONFIG),
                    subtitle="A data-driven indicator, not a guaranteed gain",
                ),
            ],
            className="grid-2",
        ),
    ],
    id="panel-overview",
)

compare_panel = html.Div(
    [
        html.Div([lap_picker("A"), lap_picker("B")], className="filter-row"),
        html.Div(id="headline", className="headline"),
        html.Div(id="sector-chips", className="sector-chips"),
        card(
            "Telemetry",
            dcc.Graph(id="telemetry-chart", config=GRAPH_CONFIG),
            subtitle="Laps aligned on the track at every section boundary. Top: time gap "
            "building up along the lap. Click a section on the map or the bar chart to zoom.",
        ),
        html.Div(
            [
                card(
                    "Track map",
                    dcc.RadioItems(
                        id="map-mode",
                        className="segmented",
                        options=[
                            {"label": "Faster per section", "value": "sections"},
                            {"label": "Speed (lap A)", "value": "speed"},
                        ],
                        value="sections",
                        inline=True,
                    ),
                    dcc.Graph(id="track-map", config=GRAPH_CONFIG),
                ),
                card(
                    "Where the time difference comes from",
                    dcc.Graph(id="section-chart", config=GRAPH_CONFIG),
                    html.P(id="uncertainty-note", className="note"),
                    subtitle="Section time A − B; grey = within measurement uncertainty",
                ),
            ],
            className="grid-2",
        ),
        card(
            html.Div(
                [
                    html.H3(id="corner-title", children="Corner detail"),
                    html.Button("Show whole lap", id="clear-section", className="ghost-button"),
                ],
                className="card-title-row",
            ),
            html.P(id="corner-subtitle", className="card-subtitle"),
            table("corner-table"),
            html.P(
                "Observed differences in the data, not causes: speed, braking and throttle "
                "interact, and line, tyres and traffic are not visible here.",
                className="note",
            ),
            card_id="corner-card",
        ),
        card("Section times", table("section-table")),
    ],
    id="panel-compare",
    hidden=True,
)

quality_panel = html.Div(
    [
        html.Div(
            [
                card(
                    "Why laps were excluded",
                    dcc.Graph(id="reasons-chart", config=GRAPH_CONFIG),
                    subtitle="Only valid laps are used for comparison",
                ),
                card(
                    "Track status of valid laps",
                    dcc.Graph(id="status-chart", config=GRAPH_CONFIG),
                    subtitle="Laps under Safety Car, VSC, red flag or passing a yellow flag "
                    "are not representative",
                ),
            ],
            className="grid-2",
        ),
        card(
            "Validity rules",
            html.Ul(
                [
                    html.Li(
                        "Lap start = geometric crossing of the start/finish line "
                        "(±0.05 s vs official timing)."
                    ),
                    html.Li("Pit-in / pit-out laps are excluded."),
                    html.Li(
                        "Laps more than 1.5% shorter or longer than the session's typical "
                        "lap left the circuit (e.g. pit lane)."
                    ),
                    html.Li("Laps with a telemetry gap over 2 s are excluded."),
                    html.Li(
                        "Representative laps: valid, green flag (no Safety Car, VSC or red "
                        "flag, and the car did not pass through a yellow-flag sector) and "
                        "within 107% of the driver's best such lap."
                    ),
                ],
                className="rules",
            ),
        ),
        card(
            "All laps",
            table(
                "laps-table",
                page_size=20,
                filter_action="native",
                sort_action="native",
                style_data_conditional=[
                    {"if": {"filter_query": "{valid} = no"}, "color": theme.MUTED}
                ],
            ),
            subtitle="Filter any column, e.g. type ANT in the driver column",
        ),
    ],
    id="panel-quality",
    hidden=True,
)

app.layout = html.Div(
    [
        dcc.Store(id="selected-section"),
        html.Header(
            [
                html.Div(
                    [
                        html.Span(className="brand-mark"),
                        html.Div(
                            [
                                html.H1("F1 Performance Analysis"),
                                html.P(
                                    "Telemetry-based lap and corner comparison · 2026 "
                                    "season · data: OpenF1"
                                ),
                            ]
                        ),
                    ],
                    className="brand",
                ),
                html.Div(
                    [
                        html.Label("Session", htmlFor="session"),
                        dcc.Dropdown(
                            id="session",
                            clearable=False,
                            className="dropdown",
                            placeholder="Select a session",
                        ),
                    ],
                    className="session-picker",
                ),
            ],
            className="topbar",
        ),
        html.Div(id="error-banner", className="error-banner", hidden=True),
        dcc.Tabs(
            id="tabs",
            value="overview",
            className="tabs",
            parent_className="tabs-parent",
            children=[
                tab("Overview", "overview"),
                tab("Telemetry comparison", "compare"),
                tab("Data quality", "quality"),
            ],
        ),
        html.Main([overview_panel, compare_panel, quality_panel]),
    ],
    className="page",
)


# --- callbacks ---------------------------------------------------------------------------


@app.callback(
    Output("panel-overview", "hidden"),
    Output("panel-compare", "hidden"),
    Output("panel-quality", "hidden"),
    Input("tabs", "value"),
)
def switch_tab(selected):
    return selected != "overview", selected != "compare", selected != "quality"


@app.callback(
    Output("session", "options"),
    Output("session", "value"),
    Output("error-banner", "children"),
    Output("error-banner", "hidden"),
    Input("tabs", "id"),  # fires once on page load
)
def load_sessions(_):
    try:
        sessions = [s for s in api.sessions() if s["processed"]]
    except api.ApiError as exc:
        return [], None, f"Cannot load sessions — {exc}. Is the API running?", False
    if not sessions:
        return [], None, "No processed sessions yet — run scripts/ingest_session.py.", False
    options = [
        {"label": f"{s['meeting_name']} · {s['session_name']}", "value": s["session_key"]}
        for s in sessions
    ]
    qualifying = [s for s in sessions if s["session_type"] == "Qualifying"]
    default = (qualifying or sessions)[-1]["session_key"]
    return options, default, "", True


@app.callback(
    Output("tiles", "children"),
    Output("gap-chart", "figure"),
    Output("results-table", "data"),
    Output("results-table", "columns"),
    Output("theory-table", "data"),
    Output("theory-table", "columns"),
    Output("potential-chart", "figure"),
    Input("session", "value"),
)
def load_overview(session_key):
    if session_key is None:
        return (no_update,) * 7
    drivers = api.drivers(session_key)
    laps = api.laps(session_key)
    theory = api.theoretical(session_key)
    timed = [d for d in drivers if d["best_lap_s"] is not None]
    fastest = timed[0] if timed else None
    n_valid = sum(lap["is_valid"] for lap in laps)
    n_repr = sum(lap["is_representative"] for lap in laps)
    ideal = theory["ideal_sectors_s"]
    ideal_detail = " · ".join(f"{s['name']} {s['driver']}" for s in theory["ideal_sectors"])
    tiles = [
        tile("Drivers", str(len(drivers))),
        tile("Laps", f"{len(laps):,}", f"{n_valid:,} valid · {n_repr:,} representative"),
        tile(
            "Fastest lap",
            theme.format_lap_time(fastest["best_lap_s"]) if fastest else "—",
            f"{fastest['full_name']}, lap {fastest['best_lap_number']}" if fastest else "",
        ),
        tile(
            "Ideal lap (best sectors)",
            theme.format_lap_time(ideal),
            f"{theme.format_delta(ideal - fastest['best_lap_s'])} vs fastest · {ideal_detail}"
            if ideal and fastest
            else "",
        ),
    ]
    results = [
        {
            "pos": d["position"] or "—",
            "driver": d["driver"],
            "name": d["full_name"],
            "team": d["team_name"] or "",
            "best": theme.format_lap_time(d["best_lap_s"]),
            "gap": "" if not d["gap_to_fastest_s"] else theme.format_delta(d["gap_to_fastest_s"]),
            "valid": f"{d['n_valid_laps']}/{d['n_laps']}",
        }
        for d in drivers
    ]
    result_cols = _columns(
        ("Pos", "pos"),
        ("Driver", "driver"),
        ("Name", "name"),
        ("Team", "team"),
        ("Best lap", "best"),
        ("Gap", "gap"),
        ("Valid laps", "valid"),
    )
    theory_rows = [
        {
            "driver": d["driver"],
            "best": theme.format_lap_time(d["best_lap_s"]),
            "theo": theme.format_lap_time(d["theoretical_sectors_s"]),
            "potential": _fmt(d["potential_sectors_s"], 3),
            "where": ", ".join(
                f"{s['name']} {s['gain_s']:.3f}"
                for s in d["sectors"]
                if s["gain_s"] and s["gain_s"] > 0.0005
            )
            or "—",
            "sections": _fmt(d["potential_sections_s"], 3),
        }
        for d in theory["drivers"]
    ]
    theory_cols = _columns(
        ("Driver", "driver"),
        ("Best lap", "best"),
        ("Best sectors", "theo"),
        ("Potential (s)", "potential"),
        ("From sectors", "where"),
        ("Sections indicator (s)", "sections"),
    )
    return (
        tiles,
        charts.gap_to_fastest(drivers),
        results,
        result_cols,
        theory_rows,
        theory_cols,
        charts.potential_gain(theory),
    )


@app.callback(
    Output("driver-a", "options"),
    Output("driver-a", "value"),
    Output("driver-b", "options"),
    Output("driver-b", "value"),
    Output("reasons-chart", "figure"),
    Output("status-chart", "figure"),
    Output("laps-table", "data"),
    Output("laps-table", "columns"),
    Input("session", "value"),
)
def load_session_details(session_key):
    if session_key is None:
        return (no_update,) * 8
    drivers = api.drivers(session_key)
    laps = api.laps(session_key)
    timed = [d for d in drivers if d["best_lap_s"] is not None]
    options = [
        {"label": f"{d['driver']} · {d['full_name']}", "value": d["driver_number"]} for d in timed
    ]
    a = timed[0]["driver_number"] if timed else None
    b = timed[1]["driver_number"] if len(timed) > 1 else a
    lap_rows = [
        {
            "driver": lap["driver"],
            "lap": lap["lap_number"],
            "time": theme.format_lap_time(lap["lap_time_s"]),
            "tyre": lap["compound"] or "",
            "valid": "yes" if lap["is_valid"] else "no",
            "reason": charts.REASON_LABELS.get(lap["invalid_reason"], lap["invalid_reason"] or ""),
            "status": charts.STATUS_LABELS.get(lap["track_status"], lap["track_status"] or ""),
            "repr": "yes" if lap["is_representative"] else "no",
            "distance": f"{lap['distance_m']:.0f}" if lap["distance_m"] else "",
        }
        for lap in laps
    ]
    lap_cols = _columns(
        ("Driver", "driver"),
        ("Lap", "lap"),
        ("Time", "time"),
        ("Tyre", "tyre"),
        ("Valid", "valid"),
        ("Reason excluded", "reason"),
        ("Track status", "status"),
        ("Representative", "repr"),
        ("Distance (m)", "distance"),
    )
    return (
        options,
        a,
        options,
        b,
        charts.invalid_reasons(laps),
        charts.track_status(laps),
        lap_rows,
        lap_cols,
    )


def _lap_options(session_key, driver_number):
    if session_key is None or driver_number is None:
        return [], None
    drivers = {d["driver_number"]: d for d in api.drivers(session_key)}
    best = drivers.get(driver_number, {}).get("best_lap_number")
    laps = [
        lap
        for lap in api.laps(session_key)
        if lap["driver_number"] == driver_number and lap["is_valid"]
    ]
    options = []
    for lap in laps:
        tags = []
        if lap["lap_number"] == best:
            tags.append("best")
        if lap["track_status"] not in ("green", None):
            tags.append(charts.STATUS_LABELS.get(lap["track_status"], lap["track_status"]))
        suffix = f"  ({', '.join(tags)})" if tags else ""
        options.append(
            {
                "label": f"Lap {lap['lap_number']} · {theme.format_lap_time(lap['lap_time_s'])}"
                f"{suffix}",
                "value": lap["lap_number"],
            }
        )
    return options, best


@app.callback(
    Output("lap-a", "options"),
    Output("lap-a", "value"),
    Input("driver-a", "value"),
    State("session", "value"),
)
def lap_options_a(driver, session_key):
    return _lap_options(session_key, driver)


@app.callback(
    Output("lap-b", "options"),
    Output("lap-b", "value"),
    Input("driver-b", "value"),
    State("session", "value"),
)
def lap_options_b(driver, session_key):
    return _lap_options(session_key, driver)


@app.callback(
    Output("selected-section", "data"),
    Input("section-chart", "clickData"),
    Input("track-map", "clickData"),
    Input("clear-section", "n_clicks"),
    Input("lap-a", "value"),
    Input("lap-b", "value"),
    Input("session", "value"),
    prevent_initial_call=True,
)
def select_section(bar_click, map_click, _clear, _lap_a, _lap_b, _session):
    click = {"section-chart": bar_click, "track-map": map_click}.get(ctx.triggered_id)
    if not click:
        return None  # cleared, or the compared laps changed
    customdata = click["points"][0].get("customdata")
    return customdata[-1] if customdata else no_update


@app.callback(
    Output("headline", "children"),
    Output("sector-chips", "children"),
    Output("telemetry-chart", "figure"),
    Output("track-map", "figure"),
    Output("section-chart", "figure"),
    Output("section-table", "data"),
    Output("section-table", "columns"),
    Output("uncertainty-note", "children"),
    Output("corner-card", "hidden"),
    Output("corner-title", "children"),
    Output("corner-subtitle", "children"),
    Output("corner-table", "data"),
    Output("corner-table", "columns"),
    Input("lap-a", "value"),
    Input("lap-b", "value"),
    Input("map-mode", "value"),
    Input("selected-section", "data"),
    State("driver-a", "value"),
    State("driver-b", "value"),
    State("session", "value"),
)
def update_comparison(lap_a, lap_b, map_mode, selected, driver_a, driver_b, session_key):
    no_corner = (True, "", "", [], [])
    if None in (lap_a, lap_b, driver_a, driver_b, session_key):
        empty = charts.empty_figure("Select two laps to compare")
        return ("", "", empty, empty, empty, [], [], "", *no_corner)
    try:
        tel_a = api.telemetry(session_key, driver_a, lap_a)
        tel_b = api.telemetry(session_key, driver_b, lap_b)
        cmp = api.compare(session_key, driver_a, lap_a, driver_b, lap_b)
        track = api.track(session_key)
    except api.ApiError as exc:
        error = charts.empty_figure(str(exc))
        return (str(exc), "", error, error, error, [], [], "", *no_corner)

    label_a = f"{cmp['lap_a']['driver']} L{lap_a}"
    label_b = f"{cmp['lap_b']['driver']} L{lap_b}"
    sections = track["sections"]
    names = [s["name"] for s in sections]
    if selected not in names:
        selected = None
    x_range = None
    if selected:
        k = names.index(selected)
        end = (
            sections[k + 1]["start_ref_m"]
            if k + 1 < len(sections)
            else (cmp["trace"]["distance_ref_m"][-1] if cmp["trace"] else None)
        )
        x_range = (sections[k]["start_ref_m"], end) if end else None

    note = (
        f"Section boundaries are timed to about ±{cmp['timing_uncertainty_s']:.2f} s, so "
        "smaller differences are shown in grey. These are observed differences, not causes."
    )
    return (
        _headline(cmp, label_a, label_b),
        _sector_chips(cmp),
        charts.telemetry_traces(tel_a, tel_b, label_a, label_b, sections, cmp["trace"], x_range),
        charts.track_map(track, tel_a, cmp, map_mode, label_a, label_b, selected),
        charts.section_deltas(cmp, label_a, label_b, selected),
        _section_rows(cmp),
        _columns(
            ("Section", "section"),
            (f"{label_a} (s)", "a"),
            (f"{label_b} (s)", "b"),
            ("Δ A − B", "delta"),
            ("", "note"),
        ),
        note,
        *_corner_detail(cmp, selected, label_a, label_b),
    )


def _headline(cmp, label_a, label_b):
    delta = cmp["lap_time_delta_s"]
    if delta is None:
        verdict = ""
    elif abs(delta) < cmp["timing_uncertainty_s"]:
        verdict = "Laps are within timing uncertainty of each other"
    else:
        faster = cmp["lap_a"]["driver"] if delta < 0 else cmp["lap_b"]["driver"]
        verdict = f"{faster} faster by {abs(delta):.3f} s"
    return [
        html.Span(
            [
                html.Span("A", className="chip chip-a"),
                f" {label_a}  ",
                html.B(theme.format_lap_time(cmp["lap_a"]["lap_time_s"])),
            ]
        ),
        html.Span("vs", className="vs"),
        html.Span(
            [
                html.Span("B", className="chip chip-b"),
                f" {label_b}  ",
                html.B(theme.format_lap_time(cmp["lap_b"]["lap_time_s"])),
            ]
        ),
        html.Span(verdict, className="verdict"),
    ]


def _sector_chips(cmp):
    chips = []
    for s in cmp["sectors"]:
        delta = s["delta_s"]
        side = "" if delta is None or delta == 0 else ("a" if delta < 0 else "b")
        chips.append(
            html.Span(
                [
                    html.Span(s["name"], className="sector-name"),
                    html.Span(theme.format_delta(delta), className="sector-delta"),
                ],
                className=f"sector-chip sector-{side}" if side else "sector-chip",
                title="Official sector time, A − B",
            )
        )
    return [html.Span("Official sectors", className="sector-label"), *chips]


def _section_rows(cmp):
    a_name, b_name = cmp["lap_a"]["driver"], cmp["lap_b"]["driver"]
    rows = []
    for s in cmp["sections"]:
        if s["within_uncertainty"]:
            note = "within uncertainty"
        elif s["faster"] == "a":
            note = f"{a_name} faster"
        elif s["faster"] == "b":
            note = f"{b_name} faster"
        else:
            note = ""
        rows.append(
            {
                "section": s["name"],
                "a": _fmt(s["time_a_s"], 3),
                "b": _fmt(s["time_b_s"], 3),
                "delta": theme.format_delta(s["delta_s"]),
                "note": note,
            }
        )
    return rows


def _corner_detail(cmp, selected, label_a, label_b):
    if not selected:
        return True, "", "", [], []
    corner_a = next((c for c in cmp["corners_a"] if c["section_name"] == selected), None)
    corner_b = next((c for c in cmp["corners_b"] if c["section_name"] == selected), None)
    if corner_a is None or corner_b is None:
        return False, selected, "No corner metrics for this section", [], []
    rows = []
    for field, label, unit, decimals in CORNER_ROWS:
        a, b = corner_a[field], corner_b[field]
        diff = a - b if a is not None and b is not None else None
        rows.append(
            {
                "metric": label,
                "a": _fmt(a, decimals),
                "b": _fmt(b, decimals),
                "diff": "—" if diff is None else f"{diff:+.{decimals}f}",
                "unit": unit,
            }
        )
    kind = {"braking": "braking corner", "lift": "lift corner", "flat": "flat-out corner"}.get(
        corner_a["corner_type"], "corner"
    )
    dip = "" if corner_a["has_speed_minimum"] else " · no speed dip: apex = corner position"
    section = next(s for s in cmp["sections"] if s["name"] == selected)
    subtitle = (
        f"{kind}{dip} · section time difference {theme.format_delta(section['delta_s'])} (A − B)"
    )
    columns = _columns(
        ("Metric", "metric"), (label_a, "a"), (label_b, "b"), ("A − B", "diff"), ("Unit", "unit")
    )
    return False, f"Corner detail · {selected}", subtitle, rows, columns


def _columns(*pairs):
    return [{"name": name, "id": key} for name, key in pairs]


def _fmt(value, decimals):
    return "—" if value is None else f"{value:.{decimals}f}"


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("DASH_PORT", 8050)), debug=False)
