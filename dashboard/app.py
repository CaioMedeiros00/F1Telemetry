"""F1 performance analysis dashboard (Plotly Dash).

Start the API first, then:  uv run python dashboard/app.py   →  http://127.0.0.1:8050
"""

import os

import api_client as api
import charts
import theme
from dash import Dash, Input, Output, State, dash_table, dcc, html, no_update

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


def card(title: str, *children, subtitle: str | None = None, class_name: str = "") -> html.Div:
    header = [html.H3(title)]
    if subtitle:
        header.append(html.P(subtitle, className="card-subtitle"))
    return html.Div(
        [html.Div(header, className="card-header"), *children], className=f"card {class_name}"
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


app.layout = html.Div(
    [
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
                dcc.Tab(
                    label="Overview",
                    value="overview",
                    className="tab",
                    selected_className="tab--selected",
                ),
                dcc.Tab(
                    label="Telemetry comparison",
                    value="compare",
                    className="tab",
                    selected_className="tab--selected",
                ),
                dcc.Tab(
                    label="Data quality",
                    value="quality",
                    className="tab",
                    selected_className="tab--selected",
                ),
            ],
        ),
        html.Main(
            [
                # Overview
                html.Div(
                    [
                        html.Div(id="tiles", className="tiles"),
                        html.Div(
                            [
                                card(
                                    "Gap to fastest lap",
                                    dcc.Graph(id="gap-chart", config=GRAPH_CONFIG),
                                    subtitle="Best valid lap per driver",
                                ),
                                card(
                                    "Classification",
                                    dash_table.DataTable(
                                        id="results-table", page_size=22, **TABLE_STYLE
                                    ),
                                ),
                            ],
                            className="grid-2",
                        ),
                    ],
                    id="panel-overview",
                ),
                # Telemetry comparison
                html.Div(
                    [
                        html.Div(
                            [
                                html.Div(
                                    [
                                        html.Span("A", className="chip chip-a"),
                                        dcc.Dropdown(
                                            id="driver-a", clearable=False, className="dropdown"
                                        ),
                                        dcc.Dropdown(
                                            id="lap-a", clearable=False, className="dropdown"
                                        ),
                                    ],
                                    className="lap-picker",
                                ),
                                html.Div(
                                    [
                                        html.Span("B", className="chip chip-b"),
                                        dcc.Dropdown(
                                            id="driver-b", clearable=False, className="dropdown"
                                        ),
                                        dcc.Dropdown(
                                            id="lap-b", clearable=False, className="dropdown"
                                        ),
                                    ],
                                    className="lap-picker",
                                ),
                            ],
                            className="filter-row",
                        ),
                        html.Div(id="headline", className="headline"),
                        card(
                            "Telemetry",
                            dcc.Graph(id="telemetry-chart", config=GRAPH_CONFIG),
                            subtitle="Speed, throttle, brake and gear against distance; "
                            "vertical lines mark track-section boundaries",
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
                                    subtitle="Section time A − B; grey = within measurement "
                                    "uncertainty",
                                ),
                            ],
                            className="grid-2",
                        ),
                        card(
                            "Section times", dash_table.DataTable(id="section-table", **TABLE_STYLE)
                        ),
                    ],
                    id="panel-compare",
                    hidden=True,
                ),
                # Data quality
                html.Div(
                    [
                        html.Div(
                            [
                                card(
                                    "Why laps were excluded",
                                    dcc.Graph(id="reasons-chart", config=GRAPH_CONFIG),
                                    subtitle="Only valid laps are used for comparison",
                                ),
                                card(
                                    "Validity rules",
                                    html.Ul(
                                        [
                                            html.Li(
                                                "Lap start = geometric crossing of the "
                                                "start/finish line (±0.05 s vs official "
                                                "timing)."
                                            ),
                                            html.Li("Pit-in / pit-out laps are excluded."),
                                            html.Li(
                                                "Laps more than 1.5% shorter or longer than the "
                                                "session's typical lap left the circuit "
                                                "(e.g. pit lane)."
                                            ),
                                            html.Li(
                                                "Laps with a telemetry gap over 2 s are excluded."
                                            ),
                                            html.Li(
                                                "Not yet excluded: Safety Car / yellow-flag laps "
                                                "and slow laps (planned)."
                                            ),
                                        ],
                                        className="rules",
                                    ),
                                ),
                            ],
                            className="grid-2",
                        ),
                        card(
                            "All laps",
                            dash_table.DataTable(
                                id="laps-table",
                                page_size=20,
                                filter_action="native",
                                sort_action="native",
                                **TABLE_STYLE,
                                style_data_conditional=[
                                    {"if": {"filter_query": "{valid} = no"}, "color": theme.MUTED}
                                ],
                            ),
                            subtitle="Filter any column, e.g. type ANT in the driver column",
                        ),
                    ],
                    id="panel-quality",
                    hidden=True,
                ),
            ]
        ),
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
def switch_tab(tab):
    return tab != "overview", tab != "compare", tab != "quality"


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
    Output("driver-a", "options"),
    Output("driver-a", "value"),
    Output("driver-b", "options"),
    Output("driver-b", "value"),
    Output("reasons-chart", "figure"),
    Output("laps-table", "data"),
    Output("laps-table", "columns"),
    Input("session", "value"),
)
def load_session(session_key):
    if session_key is None:
        return (no_update,) * 11
    drivers = api.drivers(session_key)
    laps = api.laps(session_key)
    timed = [d for d in drivers if d["best_lap_s"] is not None]
    fastest = timed[0] if timed else None
    n_valid = sum(lap["is_valid"] for lap in laps)
    tiles = [
        tile("Drivers", str(len(drivers))),
        tile("Laps", f"{len(laps):,}", f"{n_valid:,} valid for analysis"),
        tile(
            "Fastest lap",
            theme.format_lap_time(fastest["best_lap_s"]) if fastest else "—",
            f"{fastest['full_name']}, lap {fastest['best_lap_number']}" if fastest else "",
        ),
        tile(
            "Gap P1 → P2",
            theme.format_delta(timed[1]["gap_to_fastest_s"]) if len(timed) > 1 else "—",
            f"{timed[1]['driver']}" if len(timed) > 1 else "",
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
    result_cols = [
        {"name": n, "id": i}
        for n, i in (
            ("Pos", "pos"),
            ("Driver", "driver"),
            ("Name", "name"),
            ("Team", "team"),
            ("Best lap", "best"),
            ("Gap", "gap"),
            ("Valid laps", "valid"),
        )
    ]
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
            "start": lap["start_source"] or "",
            "distance": f"{lap['distance_m']:.0f}" if lap["distance_m"] else "",
        }
        for lap in laps
    ]
    lap_cols = [
        {"name": n, "id": i}
        for n, i in (
            ("Driver", "driver"),
            ("Lap", "lap"),
            ("Time", "time"),
            ("Tyre", "tyre"),
            ("Valid", "valid"),
            ("Reason excluded", "reason"),
            ("Lap start from", "start"),
            ("Distance (m)", "distance"),
        )
    ]
    return (
        tiles,
        charts.gap_to_fastest(drivers),
        results,
        result_cols,
        options,
        a,
        options,
        b,
        charts.invalid_reasons(laps),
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
    options = [
        {
            "label": f"Lap {lap['lap_number']} · {theme.format_lap_time(lap['lap_time_s'])}"
            + ("  (best)" if lap["lap_number"] == best else ""),
            "value": lap["lap_number"],
        }
        for lap in laps
    ]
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
    Output("headline", "children"),
    Output("telemetry-chart", "figure"),
    Output("track-map", "figure"),
    Output("section-chart", "figure"),
    Output("section-table", "data"),
    Output("section-table", "columns"),
    Output("uncertainty-note", "children"),
    Input("lap-a", "value"),
    Input("lap-b", "value"),
    Input("map-mode", "value"),
    State("driver-a", "value"),
    State("driver-b", "value"),
    State("session", "value"),
)
def update_comparison(lap_a, lap_b, map_mode, driver_a, driver_b, session_key):
    if None in (lap_a, lap_b, driver_a, driver_b, session_key):
        empty = charts.empty_figure("Select two laps to compare")
        return "", empty, empty, empty, [], [], ""
    try:
        tel_a = api.telemetry(session_key, driver_a, lap_a)
        tel_b = api.telemetry(session_key, driver_b, lap_b)
        cmp = api.compare(session_key, driver_a, lap_a, driver_b, lap_b)
        track = api.track(session_key)
    except api.ApiError as exc:
        error = charts.empty_figure(str(exc))
        return str(exc), error, error, error, [], [], ""

    label_a = f"{cmp['lap_a']['driver']} L{lap_a}"
    label_b = f"{cmp['lap_b']['driver']} L{lap_b}"
    delta = cmp["lap_time_delta_s"]
    if delta is None:
        verdict = ""
    elif abs(delta) < cmp["timing_uncertainty_s"]:
        verdict = "Laps are within timing uncertainty of each other"
    else:
        faster = cmp["lap_a"]["driver"] if delta < 0 else cmp["lap_b"]["driver"]
        verdict = f"{faster} faster by {abs(delta):.3f} s"
    headline = [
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
    rows = [
        {
            "section": s["name"],
            "a": f"{s['time_a_s']:.3f}" if s["time_a_s"] is not None else "—",
            "b": f"{s['time_b_s']:.3f}" if s["time_b_s"] is not None else "—",
            "delta": theme.format_delta(s["delta_s"]),
            "note": "within uncertainty"
            if s["within_uncertainty"]
            else (
                f"{cmp['lap_a']['driver']} faster"
                if s["faster"] == "a"
                else f"{cmp['lap_b']['driver']} faster"
                if s["faster"] == "b"
                else ""
            ),
        }
        for s in cmp["sections"]
    ]
    cols = [
        {"name": n, "id": i}
        for n, i in (
            ("Section", "section"),
            (f"{label_a} (s)", "a"),
            (f"{label_b} (s)", "b"),
            ("Δ A − B", "delta"),
            ("", "note"),
        )
    ]
    note = (
        f"Section boundaries are timed to about ±{cmp['timing_uncertainty_s']:.2f} s, so "
        "smaller differences are shown in grey. These are observed differences, not "
        "causes."
    )
    return (
        headline,
        charts.telemetry_traces(tel_a, tel_b, label_a, label_b, track["sections"]),
        charts.track_map(track, tel_a, cmp, map_mode, label_a, label_b),
        charts.section_deltas(cmp, label_a, label_b),
        rows,
        cols,
        note,
    )


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("DASH_PORT", 8050)), debug=False)
