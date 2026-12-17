"""Single theme definition for ProcessLens (colors, local Barlow font, spacing, chart & CSS styles)."""

from __future__ import annotations

import base64
from functools import lru_cache
from pathlib import Path

FONTS_DIR = Path(__file__).resolve().parent / "assets" / "fonts"

# Core palette
COLORS = {
    "page_bg": "#191a20",
    "card_bg": "#1f2029",
    "border": "#2c2d38",
    "text": "#e6e8ee",
    "muted": "#8b90a0",
    "blue": "#4489e4",  # CPU & primary actions
    "green": "#67c887",  # Memory
    "purple": "#6a5fac",  # Helpers
    "yellow": "#f5d06f",  # Warnings
    "red": "#e2574c",  # Stop & errors
}

# Gradients & subtle surfaces derived from palette
CHART_COLORS = {
    "cpu_line": COLORS["blue"],
    "cpu_fill_top": "rgba(68, 137, 228, 0.30)",
    "cpu_fill_bottom": "rgba(68, 137, 228, 0.01)",
    "mem_line": COLORS["green"],
    "mem_fill_top": "rgba(103, 200, 135, 0.30)",
    "mem_fill_bottom": "rgba(103, 200, 135, 0.01)",
    "helpers_bar": COLORS["purple"],
    "grid_h": "rgba(139, 144, 160, 0.16)",
    "hover_bg": "#191a20",
    "hover_border": COLORS["border"],
}

# Typography & 8px spacing scale
FONT_FAMILY = (
    '"Barlow", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif'
)

TYPOGRAPHY = {
    "page_title_px": 28,
    "section_title_px": 18,
    "big_number_px": 32,
    "label_px": 12,
    "body_px": 14,
}

SPACING = {
    "unit": 8,
    "card_padding_px": 24,
    "gap_sm_px": 16,
    "gap_md_px": 24,
    "radius_px": 8,
    "table_row_height_px": 44,
}

_FONT_WEIGHT_FILES = (
    (400, "Barlow-Regular.ttf"),
    (500, "Barlow-Medium.ttf"),
    (600, "Barlow-SemiBold.ttf"),
    (700, "Barlow-Bold.ttf"),
)


@lru_cache(maxsize=1)
def _build_local_font_faces() -> str:
    """Embed bundled Barlow TTF files as base64 data URIs so zero external requests are made."""
    rules: list[str] = []
    for weight, filename in _FONT_WEIGHT_FILES:
        font_path = FONTS_DIR / filename
        if not font_path.is_file():
            continue
        encoded = base64.b64encode(font_path.read_bytes()).decode("ascii")
        rules.append(
            "@font-face {\n"
            '    font-family: "Barlow";\n'
            f"    src: url(data:font/ttf;base64,{encoded}) format('truetype');\n"
            f"    font-weight: {weight};\n"
            "    font-style: normal;\n"
            "    font-display: swap;\n"
            "}"
        )
    return "\n".join(rules)


@lru_cache(maxsize=1)
def build_streamlit_css() -> str:
    """Generate the complete stylesheet for ProcessLens from the single theme configuration."""
    font_faces = _build_local_font_faces()
    c = COLORS
    t = TYPOGRAPHY
    s = SPACING

    return f"""
<style>
{font_faces}

/* Base page & typography */
html, body, [data-testid="stAppViewContainer"], .stApp {{
    background-color: {c["page_bg"]} !important;
    color: {c["text"]} !important;
    font-family: {FONT_FAMILY} !important;
}}

[data-testid="stAppViewContainer"] *,
[data-testid="stSidebar"] * {{
    font-family: {FONT_FAMILY};
}}

[data-testid="stHeader"] {{
    background-color: transparent !important;
}}

.block-container {{
    max-width: 1376px;
    padding-top: {s["gap_md_px"]}px !important;
    padding-bottom: {s["gap_md_px"] * 2}px !important;
    padding-left: {s["gap_md_px"]}px !important;
    padding-right: {s["gap_md_px"]}px !important;
}}

/* Spacing between Streamlit vertical blocks */
[data-testid="stVerticalBlock"] {{
    gap: {s["gap_sm_px"]}px;
}}

[data-testid="stHorizontalBlock"] {{
    gap: {s["gap_sm_px"]}px;
}}

/* Page & section titles */
h1, .pl-page-title {{
    font-size: {t["page_title_px"]}px !important;
    font-weight: 700 !important;
    color: {c["text"]} !important;
    line-height: 1.2 !important;
    margin: 0 0 {s["unit"]}px 0 !important;
    letter-spacing: -0.01em;
}}

.pl-page-subtitle {{
    font-size: {t["body_px"]}px;
    color: {c["muted"]};
    margin: 0 0 {s["gap_sm_px"]}px 0;
    line-height: 1.45;
}}

.pl-section-title, h2, h3 {{
    font-size: {t["section_title_px"]}px !important;
    font-weight: 600 !important;
    color: {c["text"]} !important;
    line-height: 1.3 !important;
    margin: 0 0 {s["unit"]}px 0 !important;
}}

.pl-section-sub {{
    font-size: {t["body_px"]}px;
    color: {c["muted"]};
    margin: 0 0 {s["gap_sm_px"]}px 0;
}}

/* Metric cards */
.pl-card {{
    background: {c["card_bg"]};
    border: 1px solid {c["border"]};
    border-radius: {s["radius_px"]}px;
    padding: {s["card_padding_px"]}px;
    min-height: 120px;
    box-sizing: border-box;
}}

.pl-card-label {{
    font-size: {t["label_px"]}px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: {c["muted"]};
    margin-bottom: {s["unit"]}px;
    line-height: 1.2;
}}

.pl-card-value {{
    font-size: {t["big_number_px"]}px;
    font-weight: 700;
    color: {c["text"]};
    line-height: 1.15;
    word-break: break-word;
    font-variant-numeric: tabular-nums;
}}

.pl-card-sub {{
    font-size: {t["body_px"] - 1}px;
    color: {c["muted"]};
    margin-top: {s["unit"]}px;
    line-height: 1.35;
}}

/* Plain-English result banner */
.pl-result-line {{
    background: {c["card_bg"]};
    border: 1px solid {c["border"]};
    border-left: 3px solid {c["blue"]};
    border-radius: {s["radius_px"]}px;
    padding: {s["gap_sm_px"]}px {s["card_padding_px"]}px;
    color: {c["text"]};
    font-size: {t["body_px"] + 1}px;
    font-weight: 500;
    line-height: 1.45;
}}

/* Bordered containers used as chart & section cards */
[data-testid="stVerticalBlockBorderWrapper"] {{
    background-color: {c["card_bg"]} !important;
    border: 1px solid {c["border"]} !important;
    border-radius: {s["radius_px"]}px !important;
    padding: {s["card_padding_px"]}px !important;
}}

.pl-chart-card-title {{
    font-size: {t["section_title_px"]}px;
    font-weight: 600;
    color: {c["text"]};
    margin: 0 0 {s["gap_sm_px"]}px 0;
    line-height: 1.3;
}}

/* Tabs */
[data-testid="stTabs"] [role="tablist"] {{
    border-bottom: 1px solid {c["border"]};
    gap: {s["gap_md_px"]}px;
    margin-bottom: {s["gap_sm_px"]}px;
}}

[data-testid="stTabs"] button[role="tab"] {{
    font-size: {t["body_px"]}px !important;
    font-weight: 600 !important;
    color: {c["muted"]} !important;
    padding: {s["unit"]}px 4px !important;
    border-bottom: 2px solid transparent !important;
}}

[data-testid="stTabs"] button[role="tab"][aria-selected="true"] {{
    color: {c["text"]} !important;
    border-bottom: 2px solid {c["blue"]} !important;
}}

/* Inputs & buttons */
[data-testid="stTextInput"] input,
[data-testid="stNumberInput"] input,
[data-baseweb="select"] > div {{
    background-color: {c["card_bg"]} !important;
    border-color: {c["border"]} !important;
    color: {c["text"]} !important;
    border-radius: {s["radius_px"]}px !important;
}}

button[kind="primary"] {{
    background-color: {c["blue"]} !important;
    border-color: {c["blue"]} !important;
    color: #ffffff !important;
    border-radius: {s["radius_px"]}px !important;
    font-weight: 600 !important;
}}

button[kind="secondary"] {{
    background-color: {c["card_bg"]} !important;
    border-color: {c["border"]} !important;
    color: {c["text"]} !important;
    border-radius: {s["radius_px"]}px !important;
    font-weight: 600 !important;
}}

/* Stop / Error button styling scoped via adjacent marker */
.pl-stop-marker + div button {{
    background-color: {c["red"]} !important;
    border-color: {c["red"]} !important;
    color: #ffffff !important;
    border-radius: {s["radius_px"]}px !important;
    font-weight: 600 !important;
}}

.pl-stop-marker + div button:hover {{
    filter: brightness(1.08);
}}

/* Alerts: yellow warnings & red errors */
[data-testid="stAlert"] {{
    border-radius: {s["radius_px"]}px !important;
    border: 1px solid {c["border"]} !important;
    background-color: {c["card_bg"]} !important;
    padding: {s["gap_sm_px"]}px !important;
}}

[data-testid="stAlert"][data-baseweb="notification"] {{
    border-left-width: 3px !important;
}}

div:has(> [data-testid="stAlertContentWarning"]) {{
    border-left: 3px solid {c["yellow"]} !important;
    color: {c["yellow"]} !important;
}}

div:has(> [data-testid="stAlertContentError"]) {{
    border-left: 3px solid {c["red"]} !important;
    color: {c["red"]} !important;
}}

/* Expander */
[data-testid="stExpander"] {{
    background-color: {c["card_bg"]} !important;
    border: 1px solid {c["border"]} !important;
    border-radius: {s["radius_px"]}px !important;
}}

[data-testid="stExpander"] summary {{
    padding: {s["gap_sm_px"]}px {s["card_padding_px"]}px !important;
    color: {c["text"]} !important;
    font-weight: 600 !important;
}}

/* Tables & rounded progress bars */
[data-testid="stDataFrame"] {{
    border: 1px solid {c["border"]} !important;
    border-radius: {s["radius_px"]}px !important;
    overflow: hidden;
    background-color: {c["card_bg"]} !important;
}}

[data-testid="stDataFrame"] table {{
    border-collapse: collapse;
}}

[data-testid="stDataFrame"] tr {{
    border-bottom: 1px solid {c["border"]} !important;
}}

[data-testid="stDataFrame"] progress {{
    border-radius: 999px !important;
    overflow: hidden;
    height: 8px !important;
}}

[data-testid="stDataFrame"] progress::-webkit-progress-bar {{
    background-color: {c["border"]} !important;
    border-radius: 999px !important;
}}

[data-testid="stDataFrame"] progress::-webkit-progress-value {{
    border-radius: 999px !important;
}}

.stCaption, [data-testid="stCaptionContainer"] {{
    color: {c["muted"]} !important;
    font-size: {t["body_px"] - 1}px !important;
}}
</style>
"""


def get_plotly_base_layout(
    *,
    height: int,
    yaxis_title: str,
    xaxis_cfg: dict[str, object] | None = None,
    yaxis_extra: dict[str, object] | None = None,
    margin: dict[str, int] | None = None,
    showlegend: bool = False,
    barmode: str | None = None,
) -> dict[str, object]:
    """Return consistent Plotly dark-card layout sourced from the single theme."""
    c = COLORS
    t = TYPOGRAPHY
    yaxis_cfg: dict[str, object] = {
        "title": {
            "text": yaxis_title,
            "font": {"color": c["muted"], "size": t["label_px"]},
        },
        "gridcolor": CHART_COLORS["grid_h"],
        "griddash": "dash",
        "gridwidth": 1,
        "showgrid": True,
        "zeroline": False,
        "rangemode": "tozero",
        "tickfont": {"color": c["muted"], "size": t["label_px"]},
    }
    if yaxis_extra:
        yaxis_cfg.update(yaxis_extra)

    base_xaxis: dict[str, object] = {
        "showgrid": False,
        "zeroline": False,
        "tickfont": {"color": c["muted"], "size": t["label_px"]},
    }
    if xaxis_cfg:
        base_xaxis.update(xaxis_cfg)

    layout: dict[str, object] = {
        "title": None,
        "showlegend": showlegend,
        "height": height,
        "paper_bgcolor": "rgba(0,0,0,0)",
        "plot_bgcolor": "rgba(0,0,0,0)",
        "font": {"family": FONT_FAMILY, "color": c["text"], "size": t["body_px"] - 1},
        "margin": margin or {"l": 54, "r": 16, "t": 8, "b": 34},
        "xaxis": base_xaxis,
        "yaxis": yaxis_cfg,
        "hovermode": "x",
        "hoverlabel": {
            "bgcolor": CHART_COLORS["hover_bg"],
            "bordercolor": CHART_COLORS["hover_border"],
            "font": {
                "family": FONT_FAMILY,
                "color": c["text"],
                "size": t["body_px"] - 1,
            },
        },
    }
    if barmode is not None:
        layout["barmode"] = barmode
    if showlegend:
        layout["legend"] = {
            "orientation": "h",
            "yanchor": "bottom",
            "y": 1.02,
            "xanchor": "left",
            "x": 0,
            "font": {"color": c["muted"], "size": t["label_px"]},
        }
    return layout
