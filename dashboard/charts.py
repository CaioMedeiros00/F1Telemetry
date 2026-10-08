"""Figure builders: API payloads in, Plotly figures out. No analysis happens here."""

import math

import plotly.graph_objects as go
import theme
from plotly.subplots import make_subplots

REASON_LABELS = {
    "pit_out_lap": "Pit-out lap",
    "pit_in_lap": "Pit-in lap",
    "no_lap_time": "No official lap time",
    "imprecise_start": "No start-line crossing",
    "distance_mismatch": "Left the circuit (pit lane)",
    "telemetry_gap": "Telemetry gap > 2 s",
    "no_telemetry": "No telemetry",
}


def empty_figure(message: str, height: int = 320) -> go.Figure:
    fig = go.Figure()
    fig.add_annotation(text=message, showarrow=False, font={"color": theme.MUTED, "size": 14})
    fig.update_layout(height=height, xaxis={"visible": False}, yaxis={"visible": False})
    return fig


# --- overview ----------------------------------------------------------------------------


def gap_to_fastest(drivers: list[dict]) -> go.Figure:
    timed = [d for d in drivers if d["best_lap_s"] is not None]
    if not timed:
        return empty_figure("No valid laps in this session")
    names = [f"P{d['position']}  {d['driver']}" for d in timed]
    gaps = [d["gap_to_fastest_s"] for d in timed]
    labels = ["Fastest" if g == 0 else theme.format_delta(g) for g in gaps]
    fig = go.Figure(
        go.Bar(
            x=gaps,
            y=names,
            orientation="h",
            marker={"color": theme.BAR, "cornerradius": 4},
            text=labels,
            textposition="outside",
            textfont={"color": theme.INK_2, "size": 11},
            cliponaxis=False,
            customdata=[[d["full_name"], theme.format_lap_time(d["best_lap_s"])] for d in timed],
            hovertemplate="%{customdata[0]}<br>Best lap %{customdata[1]}"
            "<br>Gap %{x:.3f} s<extra></extra>",
        )
    )
    fig.update_layout(
        height=max(320, 26 * len(timed) + 60),
        yaxis={"autorange": "reversed", "showgrid": False, "tickfont": {"color": theme.INK_2}},
        xaxis={
            "title": {"text": "Gap to fastest lap (s)", "font": {"color": theme.MUTED}},
            "rangemode": "tozero",
        },
        bargap=0.3,
        margin={"l": 80, "r": 64, "t": 16, "b": 48},
    )
    return fig


# --- telemetry ---------------------------------------------------------------------------


def telemetry_traces(
    tel_a: dict, tel_b: dict, label_a: str, label_b: str, sections: list[dict]
) -> go.Figure:
    rows = [
        ("speed_kmh", "Speed (km/h)", "linear"),
        ("throttle_pct", "Throttle (%)", "linear"),
        ("brake", "Brake", "hv"),
        ("gear", "Gear", "hv"),
    ]
    fig = make_subplots(
        rows=len(rows),
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.035,
        row_heights=[0.42, 0.22, 0.12, 0.24],
    )
    for tel, label, colour in ((tel_a, label_a, theme.LAP_A), (tel_b, label_b, theme.LAP_B)):
        for i, (column, title, shape) in enumerate(rows, start=1):
            fig.add_trace(
                go.Scatter(
                    x=tel["distance_m"],
                    y=tel[column],
                    mode="lines",
                    line={"color": colour, "width": 2, "shape": shape},
                    name=label,
                    legendgroup=label,
                    showlegend=i == 1,
                    hovertemplate=f"{label}: %{{y:.0f}}<extra></extra>",
                ),
                row=i,
                col=1,
            )
            fig.update_yaxes(
                title={"text": title, "font": {"color": theme.MUTED, "size": 11}}, row=i, col=1
            )

    fig.update_yaxes(range=[-0.1, 1.1], tickvals=[0, 1], ticktext=["off", "on"], row=3, col=1)
    fig.update_yaxes(range=[-5, 105], row=2, col=1)
    fig.update_xaxes(
        title={"text": "Distance from start line (m)", "font": {"color": theme.MUTED}},
        row=len(rows),
        col=1,
    )

    # Section boundaries (hairlines) with names above the speed panel.
    boundaries = [s["start_ref_m"] for s in sections]
    lap_end = max((d for d in tel_a["distance_m"] if d is not None), default=0)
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
    fig.update_layout(
        height=640,
        hovermode="x unified",
        legend={"orientation": "h", "x": 0, "y": 1.07, "yanchor": "bottom"},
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
) -> go.Figure:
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

    if mode == "speed":
        fig.add_trace(
            go.Scatter(
                x=ax,
                y=ay,
                mode="markers",
                marker={
                    "color": tel_a["speed_kmh"],
                    "colorscale": theme.SPEED_SCALE,
                    "size": 6,
                    "colorbar": {
                        "title": {"text": "km/h", "font": {"color": theme.MUTED}},
                        "thickness": 10,
                        "len": 0.6,
                        "tickfont": {"color": theme.MUTED},
                    },
                },
                customdata=list(zip(tel_a["distance_m"], tel_a["speed_kmh"], strict=True)),
                hovertemplate=f"{label_a}<br>%{{customdata[1]:.0f}} km/h at "
                "%{customdata[0]:.0f} m<extra></extra>",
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
            # Extend by one sample so consecutive sections join without gaps.
            idx = idx + [min(idx[-1] + 1, len(ax) - 1)]
            delta = s["delta_s"]
            fig.add_trace(
                go.Scatter(
                    x=[ax[i] for i in idx],
                    y=[ay[i] for i in idx],
                    mode="lines",
                    line={"color": colour, "width": 6},
                    name=name,
                    legendgroup=name,
                    showlegend=name not in shown,
                    legendrank=rank,
                    hovertemplate=f"{s['name']}: {theme.format_delta(delta)} "
                    f"({label_a} − {label_b})<extra></extra>",
                )
            )
            shown.add(name)

    # Corner numbers, pushed outward from the track's centre.
    corners = track["corners"]
    cx, cy = _rotate([c["x"] for c in corners], [c["y"] for c in corners], rot)
    mx = sum(v for v in ox if v is not None) / len(ox)
    my = sum(v for v in oy if v is not None) / len(oy)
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
    )
    return fig


# --- section comparison ------------------------------------------------------------------


def section_deltas(comparison: dict, label_a: str, label_b: str) -> go.Figure:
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
            marker={"color": colours, "cornerradius": 4},
            text=[theme.format_delta(s["delta_s"]) for s in sections],
            textposition="outside",
            textfont={"color": theme.INK_2, "size": 11},
            cliponaxis=False,
            customdata=[
                [theme.format_delta(s["delta_s"]), s["time_a_s"], s["time_b_s"]] for s in sections
            ],
            hovertemplate="%{y}<br>"
            + label_a
            + " %{customdata[1]:.3f} s · "
            + label_b
            + " %{customdata[2]:.3f} s<br>Δ %{customdata[0]}<extra></extra>",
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
    )
    return fig


# --- data quality ------------------------------------------------------------------------


def invalid_reasons(laps: list[dict]) -> go.Figure:
    counts: dict[str, int] = {}
    for lap in laps:
        if not lap["is_valid"]:
            reason = REASON_LABELS.get(lap["invalid_reason"], lap["invalid_reason"] or "Other")
            counts[reason] = counts.get(reason, 0) + 1
    if not counts:
        return empty_figure("Every lap is valid")
    items = sorted(counts.items(), key=lambda kv: kv[1], reverse=True)
    fig = go.Figure(
        go.Bar(
            x=[v for _, v in items],
            y=[k for k, _ in items],
            orientation="h",
            marker={"color": theme.BAR, "cornerradius": 4},
            text=[str(v) for _, v in items],
            textposition="outside",
            textfont={"color": theme.INK_2},
            cliponaxis=False,
            hovertemplate="%{y}: %{x} laps<extra></extra>",
        )
    )
    fig.update_layout(
        height=max(240, 34 * len(items) + 70),
        yaxis={"autorange": "reversed", "showgrid": False, "tickfont": {"color": theme.INK_2}},
        xaxis={"title": {"text": "Laps excluded from analysis", "font": {"color": theme.MUTED}}},
        bargap=0.3,
        margin={"l": 190, "r": 40, "t": 16, "b": 48},
    )
    return fig
