"""Visual tokens shared by every chart and component.

Colours follow a validated data-visualisation palette (dark mode): two categorical slots for
the compared laps (CVD ΔE 26.8 between them), a one-hue sequential ramp for speed, and neutral
chrome so the data carries the colour.
"""

import plotly.graph_objects as go
import plotly.io as pio

PAGE = "#0d0d0d"
SURFACE = "#1a1a19"
INK = "#ffffff"
INK_2 = "#c3c2b7"
MUTED = "#898781"
GRID = "#2c2c2a"
AXIS = "#383835"
NEUTRAL = "#5c5b56"  # "no meaningful difference" marks

LAP_A = "#3987e5"  # categorical slot 1 (blue)
LAP_B = "#d95926"  # categorical slot 2 (orange)
BAR = LAP_A  # single-series bars

# Sequential blue ramp (dark surface: low values recede toward the surface).
SPEED_SCALE = [
    [0.0, "#184f95"],
    [0.25, "#256abf"],
    [0.5, "#3987e5"],
    [0.75, "#86b6ef"],
    [1.0, "#cde2fb"],
]

FONT = 'system-ui, -apple-system, "Segoe UI", sans-serif'

pio.templates["f1perf"] = go.layout.Template(
    layout=go.Layout(
        font={"family": FONT, "color": INK_2, "size": 12},
        paper_bgcolor=SURFACE,
        plot_bgcolor=SURFACE,
        colorway=[LAP_A, LAP_B],
        margin={"l": 56, "r": 16, "t": 24, "b": 40},
        xaxis={
            "gridcolor": GRID,
            "linecolor": AXIS,
            "zerolinecolor": AXIS,
            "tickcolor": AXIS,
            "tickfont": {"color": MUTED},
        },
        yaxis={
            "gridcolor": GRID,
            "linecolor": AXIS,
            "zerolinecolor": AXIS,
            "tickcolor": AXIS,
            "tickfont": {"color": MUTED},
        },
        hoverlabel={"bgcolor": "#262624", "bordercolor": AXIS, "font": {"color": INK}},
        legend={"font": {"color": INK_2}, "bgcolor": "rgba(0,0,0,0)"},
    )
)
pio.templates.default = "f1perf"


def format_lap_time(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    minutes, rest = divmod(seconds, 60)
    return f"{int(minutes)}:{rest:06.3f}"


def format_delta(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    return f"{seconds:+.3f}s"
