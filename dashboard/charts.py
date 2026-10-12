"""Figure builders: API payloads in, Plotly figures out. No analysis happens here."""

import math

import plotly.graph_objects as go
from plotly.subplots import make_subplots

import theme

REASON_LABELS = {
    "pit_out_lap": "Pit-out lap",
    "pit_in_lap": "Pit-in lap",
    "no_lap_time": "No official lap time",
    "imprecise_start": "No start-line crossing",
    "distance_mismatch": "Distance inconsistent (pit lane / data fault)",
    "stream_mismatch": "Speed and position data out of sync",
    "telemetry_gap": "Telemetry gap > 2 s",
    "no_telemetry": "No telemetry",
}
STATUS_LABELS = {
    "green": "Green flag",
    "yellow": "Passed a yellow flag",
    "double_yellow": "Passed a double yellow",
    "vsc": "Virtual Safety Car",
    "sc": "Safety Car",
    "red": "Red flag",
    "unknown": "Unknown (no telemetry)",
}


def empty_figure(message: str, height: int = 320) -> go.Figure:
    fig = go.Figure()
    fig.add_annotation(text=message, showarrow=False, font={"color": theme.MUTED, "size": 14})
    fig.update_layout(height=height, xaxis={"visible": False}, yaxis={"visible": False})
    return fig


def _hbar(labels, values, texts, hover, x_title, height=None, left_margin=80) -> go.Figure:
    """Single-series horizontal bar chart with values labelled at the bar ends."""
    fig = go.Figure(
        go.Bar(
            x=values,
            y=labels,
            orientation="h",
            marker={"color": theme.BAR, "cornerradius": 4},
            text=texts,
            textposition="outside",
            textfont={"color": theme.INK_2, "size": 11},
            cliponaxis=False,
            hovertemplate=hover,
        )
    )
    fig.update_layout(
        height=height or max(240, 28 * len(labels) + 70),
        yaxis={"autorange": "reversed", "showgrid": False, "tickfont": {"color": theme.INK_2}},
        xaxis={"title": {"text": x_title, "font": {"color": theme.MUTED}}, "rangemode": "tozero"},
        bargap=0.3,
        margin={"l": left_margin, "r": 64, "t": 16, "b": 48},
    )
    return fig


# --- overview ----------------------------------------------------------------------------


def gap_to_fastest(drivers: list[dict]) -> go.Figure:
    timed = [d for d in drivers if d["best_lap_s"] is not None]
    if not timed:
        return empty_figure("No valid laps in this session")
    gaps = [d["gap_to_fastest_s"] for d in timed]
    fig = _hbar(
        [f"P{d['position']}  {d['driver']}" for d in timed],
        gaps,
        ["Fastest" if g == 0 else theme.format_delta(g) for g in gaps],
        "%{y}<br>Gap %{x:.3f} s<extra></extra>",
        "Gap to fastest lap (s)",
        height=max(320, 26 * len(timed) + 60),
    )
    return fig


def potential_gain(theoretical: dict) -> go.Figure:
    drivers = [d for d in theoretical["drivers"] if d["potential_sectors_s"] is not None]
    if not drivers:
        return empty_figure("No sector times available")
    return _hbar(
        [d["driver"] for d in drivers],
        [d["potential_sectors_s"] for d in drivers],
        [f"{d['potential_sectors_s']:.3f}s" for d in drivers],
        "%{y}: best lap could combine to %{x:.3f} s faster<extra></extra>",
        "Best lap − best sectors combined (s)",
        height=max(320, 26 * len(drivers) + 60),
        left_margin=56,
    )


# --- telemetry ---------------------------------------------------------------------------

TELEMETRY_ROWS = [
    ("gap", "Gap A − B (s)", 0.16),
    ("speed_kmh", "Speed (km/h)", 0.27),
    ("throttle_pct", "Throttle (%)", 0.15),
    ("brake", "Brake", 0.09),
    ("gear", "Gear", 0.15),
    ("rpm", "RPM", 0.18),
]


def telemetry_traces(
    tel_a: dict,
    tel_b: dict,
    label_a: str,
    label_b: str,
    sections: list[dict],
    trace: dict | None,
    x_range: tuple[float, float] | None = None,
) -> go.Figure:
    """Stacked panels against the aligned reference distance (sections line up exactly)."""
    fig = make_subplots(
        rows=len(TELEMETRY_ROWS),
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.025,
        row_heights=[h for _, _, h in TELEMETRY_ROWS],
    )
    for i, (column, title, _) in enumerate(TELEMETRY_ROWS, start=1):
        fig.update_yaxes(
            title={"text": title, "font": {"color": theme.MUTED, "size": 11}}, row=i, col=1
        )
        if column == "gap":
            if trace:
                fig.add_trace(
                    go.Scatter(
                        x=trace["distance_ref_m"],
                        y=trace["delta_s"],
                        mode="lines",
                        line={"color": theme.INK_2, "width": 2},
                        name="Gap",
                        showlegend=False,
                        hovertemplate="Gap %{y:+.3f} s<extra></extra>",
                    ),
                    row=i,
                    col=1,
                )
            fig.add_hline(y=0, line={"color": theme.AXIS, "width": 1}, row=i, col=1)
            continue
        shape = "hv" if column in ("brake", "gear") else "linear"
        for tel, label, colour in ((tel_a, label_a, theme.LAP_A), (tel_b, label_b, theme.LAP_B)):
            fig.add_trace(
                go.Scatter(
                    x=tel.get("distance_ref_m") or tel["distance_m"],
                    y=tel[column],
                    mode="lines",
                    line={"color": colour, "width": 2, "shape": shape},
                    name=label,
                    legendgroup=label,
                    showlegend=column == "speed_kmh",
                    hovertemplate=f"{label}: %{{y:.0f}}<extra></extra>",
                ),
                row=i,
                col=1,
            )

    fig.update_yaxes(range=[-0.1, 1.1], tickvals=[0, 1], ticktext=["off", "on"], row=4, col=1)
    fig.update_yaxes(range=[-5, 105], row=3, col=1)
    fig.update_xaxes(
        title={"text": "Distance along the reference lap (m)", "font": {"color": theme.MUTED}},
        row=len(TELEMETRY_ROWS),
        col=1,
    )
    fig.add_annotation(
        x=1,
        xref="paper",
        y=1.0,
        yref="y domain",
        xanchor="right",
        yanchor="bottom",
        text=f"above 0: {label_a} behind",
        showarrow=False,
        font={"color": theme.MUTED, "size": 10},
    )

    boundaries = [s["start_ref_m"] for s in sections]
    lap_end = (
        trace["distance_ref_m"][-1]
        if trace
        else max((d for d in tel_a["distance_m"] if d is not None), default=0)
    )
    for b in boundaries[1:]:
        fig.add_vline(x=b, line={"color": theme.GRID, "width": 1})
    for k, s in enumerate(sections):
        end = boundaries[k + 1] if k + 1 < len(boundaries) else lap_end
        fig.add_annotation(
            x=(s["start_ref_m"] + end) / 2,
            y=1.0,
            yref="paper",
            yanchor="bottom",
            text=s["name"],
            showarrow=False,
            font={"color": theme.MUTED, "size": 10},
        )
    if x_range:
        fig.add_vrect(x0=x_range[0], x1=x_range[1], fillcolor=theme.INK, opacity=0.04, line_width=0)
        margin = 60
        fig.update_xaxes(range=[x_range[0] - margin, x_range[1] + margin])
    fig.update_layout(
        height=820,
        hovermode="x unified",
        legend={"orientation": "h", "x": 0, "y": 1.05, "yanchor": "bottom"},
        margin={"l": 64, "r": 16, "t": 64, "b": 48},
    )
    return fig


# --- track map ---------------------------------------------------------------------------


def _rotate(xs, ys, degrees: float) -> tuple[list[float | None], list[float | None]]:
    a = math.radians(degrees)
    cos, sin = math.cos(a), math.sin(a)
    rx, ry = [], []
    for x, y in zip(xs, ys, strict=True):
        if x is None or y is None:
            rx.append(None)
            ry.append(None)
        else:
            rx.append(x * cos - y * sin)
            ry.append(x * sin + y * cos)
    return rx, ry


def track_map(
    track: dict,
    tel_a: dict,
    comparison: dict | None,
    mode: str,
    label_a: str,
    label_b: str,
    selected: str | None = None,
) -> go.Figure:
    """Track map; every lap point carries its section name as the last customdata item."""
    rot = track["rotation_deg"]
    ox, oy = _rotate(
        track["outline_x"] + track["outline_x"][:1],
        track["outline_y"] + track["outline_y"][:1],
        rot,
    )
    fig = go.Figure(
        go.Scatter(
            x=ox,
            y=oy,
            mode="lines",
            line={"color": theme.AXIS, "width": 14},
            hoverinfo="skip",
            showlegend=False,
        )
    )
    ax, ay = _rotate(tel_a["x"], tel_a["y"], rot)
    names = {s["index"]: s["name"] for s in track["sections"]}
    point_section = [names.get(int(i)) if i is not None else None for i in tel_a["section_index"]]

    if mode == "speed":
        fig.add_trace(
            go.Scatter(
                x=ax,
                y=ay,
                mode="markers",
                marker={
                    "color": tel_a["speed_kmh"],
                    "colorscale": theme.SPEED_SCALE,
                    "size": 7,
                    "colorbar": {
                        "title": {"text": "km/h", "font": {"color": theme.MUTED}},
                        "thickness": 10,
                        "len": 0.6,
                        "tickfont": {"color": theme.MUTED},
                    },
                },
                customdata=list(zip(tel_a["speed_kmh"], point_section, strict=True)),
                hovertemplate=f"{label_a}<br>%{{customdata[0]:.0f}} km/h · "
                "%{customdata[1]}<extra></extra>",
                showlegend=False,
            )
        )
    elif comparison is not None:
        style = {
            "a": (theme.LAP_A, f"{label_a} faster", 1),
            "b": (theme.LAP_B, f"{label_b} faster", 2),
            None: (theme.NEUTRAL, f"Within ±{comparison['timing_uncertainty_s']:.2f} s", 3),
        }
        shown = set()
        for s in comparison["sections"]:
            key = None if s["within_uncertainty"] or s["faster"] is None else s["faster"]
            colour, name, rank = style[key]
            idx = [i for i, sec in enumerate(tel_a["section_index"]) if sec == s["index"]]
            if not idx:
                continue
            idx = idx + [min(idx[-1] + 1, len(ax) - 1)]  # join consecutive sections
            width = 9 if s["name"] == selected else 6
            fig.add_trace(
                go.Scatter(
                    x=[ax[i] for i in idx],
                    y=[ay[i] for i in idx],
                    mode="lines",
                    line={"color": colour, "width": width},
                    name=name,
                    legendgroup=name,
                    showlegend=name not in shown,
                    legendrank=rank,
                    customdata=[[s["name"]]] * len(idx),
                    hovertemplate=f"{s['name']}: {theme.format_delta(s['delta_s'])} "
                    f"({label_a} − {label_b})<br>click to inspect<extra></extra>",
                )
            )
            shown.add(name)

    corners = track["corners"]
    cx, cy = _rotate([c["x"] for c in corners], [c["y"] for c in corners], rot)
    valid = [(x, y) for x, y in zip(ox, oy, strict=True) if x is not None]
    mx = sum(x for x, _ in valid) / len(valid)
    my = sum(y for _, y in valid) / len(valid)
    for c, x, y in zip(corners, cx, cy, strict=True):
        dx, dy = x - mx, y - my
        norm = math.hypot(dx, dy) or 1
        fig.add_annotation(
            x=x + dx / norm * 450,
            y=y + dy / norm * 450,
            text=f"{c['number']}{c['letter']}",
            showarrow=False,
            font={"color": theme.INK_2, "size": 10},
        )
    fig.add_trace(
        go.Scatter(
            x=[ox[0]],
            y=[oy[0]],
            mode="markers",
            marker={
                "symbol": "line-ew-open",
                "size": 18,
                "color": theme.INK,
                "line": {"width": 3, "color": theme.INK},
            },
            hovertemplate="Start / finish<extra></extra>",
            showlegend=False,
        )
    )
    fig.update_layout(
        height=520,
        xaxis={"visible": False},
        yaxis={"visible": False, "scaleanchor": "x", "scaleratio": 1},
        legend={"orientation": "h", "x": 0, "y": 1.0, "yanchor": "bottom"},
        margin={"l": 8, "r": 8, "t": 32, "b": 8},
        clickmode="event",
    )
    return fig


# --- section comparison ------------------------------------------------------------------


def section_deltas(
    comparison: dict, label_a: str, label_b: str, selected: str | None = None
) -> go.Figure:
    sections = [s for s in comparison["sections"] if s["delta_s"] is not None]
    if not sections:
        return empty_figure("No section times for these laps")
    colours = [
        theme.NEUTRAL
        if s["within_uncertainty"]
        else (theme.LAP_A if s["faster"] == "a" else theme.LAP_B)
        for s in sections
    ]
    fig = go.Figure(
        go.Bar(
            x=[s["delta_s"] for s in sections],
            y=[s["name"] for s in sections],
            orientation="h",
            marker={
                "color": colours,
                "cornerradius": 4,
                "line": {
                    "color": [
                        theme.INK if s["name"] == selected else colours[i]
                        for i, s in enumerate(sections)
                    ],
                    "width": 1.5,
                },
            },
            text=[theme.format_delta(s["delta_s"]) for s in sections],
            textposition="outside",
            textfont={"color": theme.INK_2, "size": 11},
            cliponaxis=False,
            customdata=[[s["name"]] for s in sections],
            hovertemplate="%{y}: Δ %{x:+.3f} s<br>click to inspect<extra></extra>",
        )
    )
    limit = max(abs(s["delta_s"]) for s in sections) * 1.35 or 0.1
    fig.add_annotation(
        x=-limit,
        y=1.0,
        yref="paper",
        yanchor="bottom",
        xanchor="left",
        text=f"◀ {label_a} faster",
        showarrow=False,
        font={"color": theme.LAP_A, "size": 11},
    )
    fig.add_annotation(
        x=limit,
        y=1.0,
        yref="paper",
        yanchor="bottom",
        xanchor="right",
        text=f"{label_b} faster ▶",
        showarrow=False,
        font={"color": theme.LAP_B, "size": 11},
    )
    fig.update_layout(
        height=max(300, 30 * len(sections) + 80),
        xaxis={
            "range": [-limit, limit],
            "zeroline": True,
            "zerolinewidth": 1,
            "title": {
                "text": f"Section time difference, {label_a} − {label_b} (s)",
                "font": {"color": theme.MUTED},
            },
        },
        yaxis={"autorange": "reversed", "showgrid": False, "tickfont": {"color": theme.INK_2}},
        bargap=0.3,
        margin={"l": 72, "r": 24, "t": 32, "b": 48},
        clickmode="event",
    )
    return fig


# --- data quality ------------------------------------------------------------------------


def _count_chart(counts: dict[str, int], x_title: str, empty: str) -> go.Figure:
    if not counts:
        return empty_figure(empty)
    items = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)
    return _hbar(
        [k for k, _ in items],
        [v for _, v in items],
        [str(v) for _, v in items],
        "%{y}: %{x} laps<extra></extra>",
        x_title,
        height=max(240, 34 * len(items) + 70),
        left_margin=190,
    )


def invalid_reasons(laps: list[dict]) -> go.Figure:
    counts: dict[str, int] = {}
    for lap in laps:
        if not lap["is_valid"]:
            reason = REASON_LABELS.get(lap["invalid_reason"], lap["invalid_reason"] or "Other")
            counts[reason] = counts.get(reason, 0) + 1
    return _count_chart(counts, "Laps excluded from analysis", "Every lap is valid")


def track_status(laps: list[dict]) -> go.Figure:
    counts: dict[str, int] = {}
    for lap in laps:
        if lap["is_valid"]:
            label = STATUS_LABELS.get(lap["track_status"], lap["track_status"] or "Unknown")
            counts[label] = counts.get(label, 0) + 1
    return _count_chart(counts, "Valid laps by track status", "No valid laps")
