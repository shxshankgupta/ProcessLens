"""Single theme definition for ProcessLens (dark + ui_changes light palette, Barlow font, charts & CSS)."""

from __future__ import annotations

import base64
from functools import lru_cache
from pathlib import Path
from typing import Literal

ThemeMode = Literal["dark", "light"]

FONTS_DIR = Path(__file__).resolve().parent / "assets" / "fonts"

# Dark theme palette (preserved default)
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

# Exact light theme palette extracted from ui_changes.pdf
LIGHT_COLORS = {
    "page_bg": "#f6ebdd",
    "card_bg": "#fffaf1",
    "border": "#dfd1be",
    "text": "#30271f",
    "muted": "#65574b",
    "blue": "#4a6d86",  # CPU line & label
    "green": "#325945",  # Active forest green
    "purple": "#c2a4c1",  # Top 5 helpers bar
    "yellow": "#e9d39d",  # Warnings border
    "red": "#873b2f",  # Stop & errors accent
}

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
    "cmp_a_bar": COLORS["blue"],
    "cmp_b_bar": COLORS["green"],
}

LIGHT_CHART_COLORS = {
    "cpu_line": "#4a6d86",
    "cpu_fill_top": "rgba(74, 109, 134, 0.18)",
    "cpu_fill_bottom": "rgba(74, 109, 134, 0.02)",
    "mem_line": "#608367",
    "mem_fill_top": "rgba(96, 131, 103, 0.18)",
    "mem_fill_bottom": "rgba(96, 131, 103, 0.02)",
    "helpers_bar": "#c2a4c1",
    "grid_h": "rgba(223, 209, 190, 0.65)",
    "hover_bg": "#fffaf1",
    "hover_border": "#dfd1be",
    "cmp_a_bar": "#84a7bb",
    "cmp_b_bar": "#d99576",
}

UI_TOKENS = {
    "dark": {
        **COLORS,
        "surface_alt": "#1f2029",
        "surface_inset": "rgba(25, 26, 32, 0.55)",
        "border_strong": "#3a3c4a",
        "divider": "#2c2d38",
        "nav_active_bg": "rgba(103, 200, 135, 0.12)",
        "nav_active_border": COLORS["green"],
        "nav_badge_bg": COLORS["green"],
        "nav_badge_fg": COLORS["page_bg"],
        "banner_bg": "rgba(103, 200, 135, 0.08)",
        "banner_border": "rgba(103, 200, 135, 0.28)",
        "pill_cpu_bg": "rgba(68, 137, 228, 0.16)",
        "pill_cpu_fg": COLORS["blue"],
        "pill_mem_bg": "rgba(103, 200, 135, 0.16)",
        "pill_mem_fg": COLORS["green"],
        "pill_warn_bg": "rgba(245, 208, 111, 0.16)",
        "pill_warn_fg": COLORS["yellow"],
        "pill_purple_bg": "rgba(106, 95, 172, 0.24)",
        "pill_purple_fg": "#b8aff7",
        "primary_btn_bg": COLORS["blue"],
        "primary_btn_border": COLORS["blue"],
        "primary_btn_fg": "#ffffff",
        "primary_btn_disabled_bg": "rgba(68, 137, 228, 0.22)",
        "primary_btn_disabled_border": "rgba(68, 137, 228, 0.36)",
        "primary_btn_disabled_fg": COLORS["muted"],
        "secondary_btn_bg": COLORS["card_bg"],
        "secondary_btn_border": COLORS["border"],
        "secondary_btn_fg": COLORS["text"],
        "stop_bg": COLORS["red"],
        "stop_border": COLORS["red"],
        "stop_fg": "#ffffff",
        "delete_bg": "rgba(226, 87, 76, 0.14)",
        "delete_border": "rgba(226, 87, 76, 0.45)",
        "delete_fg": COLORS["red"],
        "warn_bg": COLORS["card_bg"],
        "warn_border": COLORS["yellow"],
        "warn_fg": COLORS["yellow"],
        "err_bg": COLORS["card_bg"],
        "err_border": COLORS["red"],
        "err_fg": COLORS["red"],
        "cmp_a_bg": "rgba(68, 137, 228, 0.16)",
        "cmp_a_fg": COLORS["blue"],
        "cmp_b_bg": "rgba(103, 200, 135, 0.16)",
        "cmp_b_fg": COLORS["green"],
        "selected_row_bg": "rgba(103, 200, 135, 0.16)",
        "table_header_bg": "rgba(25, 26, 32, 0.45)",
        "progress_track": COLORS["border"],
        "progress_mem": COLORS["green"],
        "progress_cpu": COLORS["blue"],
        "focus_ring": COLORS["blue"],
        "color_scheme": "dark",
    },
    "light": {
        **LIGHT_COLORS,
        "surface_alt": "#f2e5d4",
        "surface_inset": "#fcf5e9",
        "border_strong": "#ac9a87",
        "divider": "#e7dccd",
        "nav_active_bg": "#e2ead4",
        "nav_active_border": "#325945",
        "nav_badge_bg": "#325945",
        "nav_badge_fg": "#fffaf1",
        "banner_bg": "#edf0e3",
        "banner_border": "#d6dfd0",
        "pill_cpu_bg": "#dfe9ee",
        "pill_cpu_fg": "#4a6d86",
        "pill_mem_bg": "#edf0e3",
        "pill_mem_fg": "#608367",
        "pill_warn_bg": "#f9e8bd",
        "pill_warn_fg": "#694b1e",
        "pill_purple_bg": "rgba(194, 164, 193, 0.30)",
        "pill_purple_fg": "#5a3f59",
        "primary_btn_bg": "#e2ead4",
        "primary_btn_border": "#b5c7ae",
        "primary_btn_fg": "#325945",
        "primary_btn_disabled_bg": "rgba(226, 234, 212, 0.65)",
        "primary_btn_disabled_border": "#dfd1be",
        "primary_btn_disabled_fg": "#65574b",
        "secondary_btn_bg": "#f2e5d4",
        "secondary_btn_border": "#dfd1be",
        "secondary_btn_fg": "#30271f",
        "stop_bg": "#f5dcd4",
        "stop_border": "#e3bdb1",
        "stop_fg": "#873b2f",
        "delete_bg": "#f5dcd4",
        "delete_border": "#e3bdb1",
        "delete_fg": "#873b2f",
        "warn_bg": "#f9e8bd",
        "warn_border": "#e9d39d",
        "warn_fg": "#694b1e",
        "err_bg": "#f5dcd4",
        "err_border": "#873b2f",
        "err_fg": "#873b2f",
        "cmp_a_bg": "#dfe9ee",
        "cmp_a_fg": "#4a6d86",
        "cmp_b_bg": "#f5dcd4",
        "cmp_b_fg": "#873b2f",
        "selected_row_bg": "#e2ead4",
        "table_header_bg": "#f2e5d4",
        "progress_track": "#e7dccd",
        "progress_mem": "#608367",
        "progress_cpu": "#84a7bb",
        "focus_ring": "#325945",
        "color_scheme": "light",
    },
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


def _normalize_mode(theme_mode: str) -> ThemeMode:
    return "light" if theme_mode == "light" else "dark"


def get_theme_palette(theme_mode: str = "dark") -> dict[str, str]:
    """Return UI color tokens for the active theme ('dark' or 'light')."""
    return UI_TOKENS[_normalize_mode(theme_mode)]


def get_chart_palette(theme_mode: str = "dark") -> dict[str, str]:
    """Return chart color tokens for the active theme ('dark' or 'light')."""
    return LIGHT_CHART_COLORS if _normalize_mode(theme_mode) == "light" else CHART_COLORS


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


@lru_cache(maxsize=2)
def build_streamlit_css(theme_mode: str = "dark") -> str:
    """Generate the complete stylesheet for ProcessLens for the requested theme mode."""
    font_faces = _build_local_font_faces()
    c = get_theme_palette(theme_mode)
    t = TYPOGRAPHY
    s = SPACING

    return f"""
<style>
{font_faces}

:root {{
    color-scheme: {c["color_scheme"]};
}}

/* Base page & typography (never override Streamlit Material icon fonts) */
html, body, [data-testid="stAppViewContainer"], .stApp {{
    background-color: {c["page_bg"]} !important;
    color: {c["text"]} !important;
    font-family: {FONT_FAMILY} !important;
}}

[data-testid="stAppViewContainer"] h1,
[data-testid="stAppViewContainer"] h2,
[data-testid="stAppViewContainer"] h3,
[data-testid="stAppViewContainer"] h4,
[data-testid="stAppViewContainer"] p,
[data-testid="stAppViewContainer"] label,
[data-testid="stAppViewContainer"] input,
[data-testid="stAppViewContainer"] textarea,
[data-testid="stAppViewContainer"] select,
[data-testid="stAppViewContainer"] button,
[data-testid="stAppViewContainer"] th,
[data-testid="stAppViewContainer"] td,
[data-testid="stMarkdownContainer"],
[data-testid="stCaptionContainer"],
[data-baseweb="select"] {{
    font-family: {FONT_FAMILY};
}}

[data-testid="stIconMaterial"],
[data-testid="stExpanderToggleIcon"],
span[translate="no"],
.material-icons,
[class*="material"] {{
    font-family: "Material Symbols Rounded", "Material Icons" !important;
}}

code, pre, kbd, samp {{
    font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace !important;
    color: {c["text"]};
}}

[data-testid="stHeader"] {{
    background-color: transparent !important;
    pointer-events: none !important;
}}

[data-testid="stToolbar"],
[data-testid="stToolbar"] *,
[data-testid="stExpandSidebarButton"] {{
    pointer-events: auto !important;
}}

[data-testid="stHeader"] button,
[data-testid="stToolbar"] button,
[data-testid="stToolbar"] svg {{
    color: {c["muted"]} !important;
    fill: {c["muted"]} !important;
}}

.block-container {{
    max-width: 1376px;
    padding-top: 44px !important;
    padding-bottom: {s["gap_md_px"] * 2}px !important;
    padding-left: {s["gap_md_px"]}px !important;
    padding-right: {s["gap_md_px"]}px !important;
}}

/* Consistent 8px-grid spacing */
[data-testid="stVerticalBlock"] {{
    gap: {s["gap_sm_px"]}px !important;
}}

[data-testid="stHorizontalBlock"] {{
    gap: {s["gap_sm_px"]}px !important;
}}

.pl-section-gap {{
    height: {s["unit"]}px;
}}

hr {{
    border-color: {c["divider"]} !important;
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

/* Metric cards & unified metric strip */
.pl-card {{
    background: {c["card_bg"]};
    border: 1px solid {c["border"]};
    border-radius: {s["radius_px"]}px;
    padding: {s["card_padding_px"]}px;
    min-height: 112px;
    box-sizing: border-box;
}}

.pl-card-label, .pl-pill {{
    display: inline-block;
    font-size: {t["label_px"] - 1}px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    padding: 3px 8px;
    border-radius: 6px;
    margin-bottom: {s["unit"]}px;
    line-height: 1.25;
}}

.pl-card-label {{
    padding: 0;
    font-size: {t["label_px"]}px;
    font-weight: 600;
    color: {c["muted"]};
}}

.pl-pill-cpu {{
    background: {c["pill_cpu_bg"]};
    color: {c["pill_cpu_fg"]};
}}

.pl-pill-mem {{
    background: {c["pill_mem_bg"]};
    color: {c["pill_mem_fg"]};
}}

.pl-pill-warn {{
    background: {c["pill_warn_bg"]};
    color: {c["pill_warn_fg"]};
}}

.pl-pill-purple {{
    background: {c["pill_purple_bg"]};
    color: {c["pill_purple_fg"]};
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

.pl-metric-strip {{
    background: {c["card_bg"]};
    border: 1px solid {c["border"]};
    border-radius: {s["radius_px"]}px;
    display: grid;
    grid-template-columns: repeat(var(--pl-cols, 3), minmax(0, 1fr));
    overflow: hidden;
    box-sizing: border-box;
}}

.pl-metric-strip--compact {{
    background: {c["surface_inset"]};
    margin-bottom: {s["gap_sm_px"]}px;
}}

.pl-metric-cell {{
    padding: 20px {s["card_padding_px"]}px;
    min-width: 0;
    box-sizing: border-box;
}}

.pl-metric-cell + .pl-metric-cell {{
    border-left: 1px solid {c["divider"]};
}}

/* Plain-English result banner */
.pl-result-line {{
    background: {c["banner_bg"]};
    border: 1px solid {c["banner_border"]};
    border-radius: {s["radius_px"]}px;
    padding: 14px 18px;
    color: {c["text"]};
    font-size: {t["body_px"] + 1}px;
    font-weight: 500;
    line-height: 1.45;
    margin: 0 !important;
}}

/* Bordered containers used as chart & section cards */
[class*="st-key-pl_chart_card"],
[class*="st-key-cmp_box_"],
[class*="st-key-adv_"],
[data-testid="stVerticalBlockBorderWrapper"] {{
    background-color: {c["card_bg"]} !important;
    border: 1px solid {c["border"]} !important;
    border-radius: {s["radius_px"]}px !important;
    padding: {s["card_padding_px"]}px !important;
    box-sizing: border-box !important;
}}

[class*="st-key-adv_metric_"] {{
    background-color: {c["surface_inset"]} !important;
}}

.pl-chart-card-title {{
    font-size: {t["section_title_px"]}px;
    font-weight: 600;
    color: {c["text"]};
    margin: 0 0 {s["gap_sm_px"]}px 0;
    line-height: 1.3;
}}

.pl-empty-chart {{
    min-height: 180px;
    display: flex;
    align-items: center;
    justify-content: center;
    color: {c["muted"]};
    font-size: {t["body_px"]}px;
    border: 1px dashed {c["border"]};
    border-radius: {s["radius_px"]}px;
}}

/* Shared compact wordmark header + theme toggle + 4-card navigation */
.pl-brand-row {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin: 0;
    min-height: 36px;
}}

.pl-brand {{
    font-size: 22px;
    font-weight: 700;
    color: {c["text"]};
    letter-spacing: -0.02em;
}}

[class*="st-key-light_theme_toggle"] {{
    display: flex;
    justify-content: flex-end;
    position: relative;
    z-index: 2;
}}

[class*="st-key-light_theme_toggle"] label {{
    cursor: pointer !important;
}}

[class*="st-key-light_theme_toggle"] label p {{
    color: {c["muted"]} !important;
    font-size: {t["body_px"] - 1}px !important;
    font-weight: 500 !important;
}}

[class*="st-key-nav_btn_"] button {{
    position: relative;
    display: flex !important;
    justify-content: space-between !important;
    align-items: flex-start !important;
    text-align: left !important;
    min-height: 76px !important;
    background: {c["card_bg"]} !important;
    border: 1px solid {c["border"]} !important;
    border-radius: {s["radius_px"]}px !important;
    padding: 14px 16px !important;
    transition: border-color 120ms ease, background-color 120ms ease;
}}

[class*="st-key-nav_btn_"] button:hover {{
    border-color: {c["nav_active_border"]} !important;
}}

[class*="st-key-nav_btn_"] button:focus-visible,
button:focus-visible,
[data-testid="stTextInput"] input:focus-visible,
[data-testid="stNumberInput"] input:focus-visible {{
    outline: 2px solid {c["focus_ring"]} !important;
    outline-offset: 2px !important;
}}

[class*="st-key-nav_btn_"] button [data-testid="stMarkdownContainer"] {{
    display: flex !important;
    flex-direction: column !important;
    align-items: flex-start !important;
    justify-content: flex-start !important;
    gap: 3px !important;
    text-align: left !important;
    width: 100% !important;
    min-width: 0 !important;
}}

[class*="st-key-nav_btn_"] button [data-testid="stMarkdownContainer"] p {{
    display: block !important;
    width: 100% !important;
    white-space: normal !important;
    overflow: visible !important;
    text-overflow: unset !important;
    text-align: left !important;
}}

[class*="st-key-nav_btn_"] button [data-testid="stMarkdownContainer"] p:first-child {{
    font-size: 16px !important;
    font-weight: 600 !important;
    color: {c["text"]} !important;
    margin: 0 !important;
    line-height: 1.25 !important;
}}

[class*="st-key-nav_btn_"] button [data-testid="stMarkdownContainer"] p:last-child {{
    font-size: 13px !important;
    font-weight: 400 !important;
    color: {c["muted"]} !important;
    margin: 0 !important;
    line-height: 1.3 !important;
}}

[class*="st-key-nav_btn_"] button::after {{
    content: "›";
    color: {c["muted"]};
    font-size: 18px;
    line-height: 1.1;
    margin-left: 12px;
    flex-shrink: 0;
}}

/* Inline labels & Compare selectors/table */
.pl-inline-label {{
    font-size: {t["body_px"] - 1}px;
    font-weight: 500;
    color: {c["muted"]};
    text-align: right;
    white-space: nowrap;
}}

.pl-setting-label {{
    font-size: {t["body_px"]}px;
    font-weight: 600;
    color: {c["text"]};
    line-height: 1.35;
}}

.pl-cmp-badge {{
    display: inline-block;
    font-size: {t["label_px"]}px;
    font-weight: 600;
    padding: 3px 10px;
    border-radius: 999px;
    margin-bottom: 6px;
}}

.pl-cmp-badge--a {{
    background: {c["cmp_a_bg"]};
    color: {c["cmp_a_fg"]};
}}

.pl-cmp-badge--b {{
    background: {c["cmp_b_bg"]};
    color: {c["cmp_b_fg"]};
}}

.pl-data-table-wrap {{
    width: 100%;
    overflow-x: auto;
    overflow-y: hidden;
    background: {c["card_bg"]};
    border: 1px solid {c["border"]};
    border-radius: {s["radius_px"]}px;
    box-sizing: border-box;
}}

/* Single-scroll themed Running macOS Apps table (matches ui_changes.pdf & dark palette) */
[class*="st-key-home_apps_box"] {{
    background: {c["card_bg"]} !important;
    border: 1px solid {c["border"]} !important;
    border-radius: {s["radius_px"]}px !important;
    width: 100% !important;
    max-width: 100% !important;
    max-height: 440px !important;
    overflow-x: auto !important;
    overflow-y: auto !important;
    gap: 0 !important;
    box-sizing: border-box !important;
    padding: 0 !important;
}}

[class*="st-key-home_apps_box"] [data-testid="stVerticalBlock"] {{
    gap: 0 !important;
    overflow: visible !important;
}}

[class*="st-key-home_apps_box"] [data-testid="stElementContainer"],
[class*="st-key-home_apps_box"] [data-testid="stMarkdownContainer"] {{
    margin: 0 !important;
}}

.pl-apps-header {{
    position: sticky;
    top: 0;
    z-index: 4;
    display: grid;
    grid-template-columns: 44px minmax(200px, 2.5fr) 86px minmax(185px, 2.2fr) minmax(175px, 2fr) 156px;
    min-width: 780px;
    width: 100%;
    align-items: center;
    background: {c["table_header_bg"]};
    border-bottom: 1px solid {c["border"]};
    padding: 11px 16px 11px 0;
    font-size: {t["label_px"]}px;
    font-weight: 600;
    color: {c["muted"]};
    box-sizing: border-box;
}}

.pl-apps-header .num {{
    text-align: right;
    padding-right: 12px;
}}

[class*="st-key-home_apps_box"] [data-testid="stHorizontalBlock"] {{
    display: flex !important;
    flex-wrap: nowrap !important;
    align-items: center !important;
    gap: 0 !important;
    min-width: 780px !important;
    width: 100% !important;
    min-height: {s["table_row_height_px"]}px !important;
    border-bottom: 1px solid {c["divider"]} !important;
    background: {c["card_bg"]};
    transition: background-color 100ms ease;
    box-sizing: border-box;
}}

[class*="st-key-home_apps_box"] [data-testid="stHorizontalBlock"]:last-of-type {{
    border-bottom: none !important;
}}

[class*="st-key-home_apps_box"] [data-testid="stHorizontalBlock"]:hover {{
    background: {c["surface_inset"]};
}}

[class*="st-key-home_apps_box"] [data-testid="stHorizontalBlock"]:has(input:checked) {{
    background: {c["selected_row_bg"]} !important;
}}

[class*="st-key-home_apps_box"] [data-testid="stHorizontalBlock"] > div:first-child {{
    flex: 0 0 44px !important;
    width: 44px !important;
    min-width: 44px !important;
    max-width: 44px !important;
    display: flex !important;
    align-items: center !important;
    justify-content: center !important;
    padding: 0 0 0 8px !important;
}}

[class*="st-key-home_apps_box"] [data-testid="stHorizontalBlock"] > div:last-child {{
    flex: 1 1 auto !important;
    min-width: 0 !important;
    padding: 0 16px 0 0 !important;
}}

[class*="st-key-home_apps_box"] [data-testid="stCheckbox"] {{
    margin: 0 !important;
    display: flex;
    justify-content: center;
}}

[class*="st-key-home_apps_box"] [data-testid="stCheckbox"] label {{
    margin: 0 !important;
    padding: 6px !important;
}}

.pl-app-row-grid {{
    display: grid;
    grid-template-columns: minmax(200px, 2.5fr) 86px minmax(185px, 2.2fr) minmax(175px, 2fr) 156px;
    align-items: center;
    min-height: {s["table_row_height_px"] - 2}px;
    font-size: {t["body_px"]}px;
    color: {c["text"]};
}}

.pl-app-name {{
    font-weight: 600;
    color: {c["text"]};
    padding-right: 12px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
}}

.pl-app-proc {{
    text-align: right;
    padding-right: 12px;
    font-variant-numeric: tabular-nums;
    color: {c["text"]};
}}

.pl-bar-cell {{
    display: flex;
    align-items: center;
    gap: 10px;
    padding-right: 16px;
}}

.pl-bar-track {{
    flex: 1 1 auto;
    height: 8px;
    border-radius: 999px;
    background: {c["progress_track"]};
    overflow: hidden;
}}

.pl-bar-fill {{
    height: 100%;
    border-radius: 999px;
}}

.pl-bar-fill--mem {{
    background: {c["progress_mem"]};
}}

.pl-bar-fill--cpu {{
    background: {c["progress_cpu"]};
}}

.pl-bar-val {{
    flex: 0 0 68px;
    text-align: right;
    font-variant-numeric: tabular-nums;
    font-size: {t["body_px"] - 1}px;
    color: {c["text"]};
    white-space: nowrap;
}}

.pl-app-group {{
    color: {c["muted"]};
    font-size: {t["body_px"] - 1}px;
    white-space: nowrap;
}}

table.pl-data-table {{
    width: 100%;
    min-width: 520px;
    border-collapse: collapse;
    font-size: {t["body_px"]}px;
    color: {c["text"]};
}}

table.pl-data-table th {{
    text-align: left;
    font-size: {t["label_px"]}px;
    font-weight: 600;
    color: {c["muted"]};
    padding: 12px 18px;
    border-bottom: 1px solid {c["border"]};
    background: {c["table_header_bg"]};
    white-space: nowrap;
}}

table.pl-data-table td {{
    padding: 12px 18px;
    border-bottom: 1px solid {c["divider"]};
    color: {c["text"]};
    vertical-align: middle;
}}

table.pl-data-table tbody tr.is-selected td {{
    background: {c["selected_row_bg"]};
    font-weight: 600;
}}

table.pl-data-table tbody tr:last-child td {{
    border-bottom: none;
}}

table.pl-data-table th.num,
table.pl-data-table td.num {{
    text-align: right;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
}}

/* Inputs, Selectboxes, Stepper buttons & Checkboxes */
[data-testid="stTextInput"] div[data-baseweb="input"],
[data-testid="stTextInput"] div[data-baseweb="base-input"],
[data-testid="stNumberInput"] div[data-baseweb="input"],
[data-testid="stNumberInput"] div[data-baseweb="base-input"],
[data-testid="stTextInputRootElement"],
[data-testid="stNumberInputContainer"] {{
    background-color: {c["card_bg"]} !important;
    border-color: {c["border"]} !important;
    border-radius: {s["radius_px"]}px !important;
    box-shadow: none !important;
}}

[data-testid="stTextInput"] input,
[data-testid="stNumberInput"] input {{
    background-color: {c["card_bg"]} !important;
    color: {c["text"]} !important;
    -webkit-text-fill-color: {c["text"]} !important;
}}

[data-testid="stTextInput"] input::placeholder {{
    color: {c["muted"]} !important;
    -webkit-text-fill-color: {c["muted"]} !important;
    opacity: 0.9 !important;
}}

[data-testid="stNumberInput"] button {{
    background-color: {c["card_bg"]} !important;
    color: {c["muted"]} !important;
    border-color: {c["border"]} !important;
}}

[data-testid="stSelectbox"] > div:not([data-testid="stWidgetLabel"]) > div:first-child,
[data-testid="stSelectbox"] [data-baseweb="select"] > div,
[data-testid="stSelectbox"] [data-baseweb="select"] > div > div,
[data-baseweb="select"] > div,
[data-baseweb="select"] > div > div {{
    background-color: {c["card_bg"]} !important;
    border-color: {c["border"]} !important;
    color: {c["text"]} !important;
    border-radius: {s["radius_px"]}px !important;
}}

[data-testid="stSelectbox"] input,
[data-baseweb="select"] input,
[data-baseweb="select"] span,
[data-baseweb="select"] div,
[data-testid="stWidgetLabel"] p {{
    color: {c["text"]} !important;
    -webkit-text-fill-color: {c["text"]} !important;
}}

[data-testid="stSelectbox"] input {{
    background-color: transparent !important;
}}

[data-testid="stSelectbox"] button,
[data-testid="stSelectbox"] svg,
[data-baseweb="select"] svg {{
    fill: {c["muted"]} !important;
    color: {c["muted"]} !important;
}}

[data-testid="stSelectboxVirtualDropdown"],
[data-testid="stSelectboxVirtualDropdown"] > div,
[data-baseweb="popover"],
[data-baseweb="popover"] > div,
[data-baseweb="menu"],
ul[role="listbox"],
[role="listbox"],
[role="option"] {{
    background-color: {c["card_bg"]} !important;
    color: {c["text"]} !important;
    border-color: {c["border"]} !important;
}}

[role="option"]:hover,
[role="option"][aria-selected="true"] {{
    background-color: {c["surface_alt"]} !important;
}}

[data-testid="stCheckbox"] label p {{
    color: {c["text"]} !important;
}}

/* Toggle switch styling */
[class*="st-key-light_theme_toggle"] [data-testid="stCheckbox"] label > div:first-of-type {{
    background-color: {c["progress_track"]} !important;
    border: 1px solid {c["border"]} !important;
}}

[class*="st-key-light_theme_toggle"] [data-testid="stCheckbox"] label:has(input:checked) > div:first-of-type,
[class*="st-key-light_theme_toggle"] [data-testid="stCheckbox"] label[data-selected="true"] > div:first-of-type {{
    background-color: {c["nav_badge_bg"]} !important;
    border-color: {c["nav_badge_bg"]} !important;
}}

[class*="st-key-light_theme_toggle"] [data-testid="stCheckbox"] label > div:first-of-type > div {{
    background-color: #ffffff !important;
}}

/* Regular checkboxes (Monitor table rows & Advanced checkbox) */
[data-testid="stCheckbox"]:not([class*="st-key-light_theme_toggle"] *) label > div:first-of-type {{
    background-color: {c["card_bg"]} !important;
    border: 1.5px solid {c["border_strong"]} !important;
    border-radius: 4px !important;
}}

[data-testid="stCheckbox"]:not([class*="st-key-light_theme_toggle"] *) label:has(input:checked) > div:first-of-type,
[data-testid="stCheckbox"]:not([class*="st-key-light_theme_toggle"] *) label[data-selected="true"] > div:first-of-type {{
    background-color: {c["nav_badge_bg"]} !important;
    border-color: {c["nav_badge_bg"]} !important;
}}

[data-testid="stCheckbox"]:not([class*="st-key-light_theme_toggle"] *) label:has(input:checked) svg,
[data-testid="stCheckbox"]:not([class*="st-key-light_theme_toggle"] *) label[data-selected="true"] svg {{
    color: {c["nav_badge_fg"]} !important;
    stroke: {c["nav_badge_fg"]} !important;
}}

/* Buttons */
button[kind="primary"] {{
    background-color: {c["primary_btn_bg"]} !important;
    border-color: {c["primary_btn_border"]} !important;
    color: {c["primary_btn_fg"]} !important;
    border-radius: {s["radius_px"]}px !important;
    font-weight: 600 !important;
}}

button[kind="primary"]:disabled {{
    background-color: {c["primary_btn_disabled_bg"]} !important;
    border-color: {c["primary_btn_disabled_border"]} !important;
    color: {c["primary_btn_disabled_fg"]} !important;
    opacity: 1 !important;
}}

button[kind="secondary"] {{
    background-color: {c["secondary_btn_bg"]} !important;
    border-color: {c["secondary_btn_border"]} !important;
    color: {c["secondary_btn_fg"]} !important;
    border-radius: {s["radius_px"]}px !important;
    font-weight: 600 !important;
}}

[data-testid="stDownloadButton"] button {{
    background-color: {c["primary_btn_bg"]} !important;
    border-color: {c["primary_btn_border"]} !important;
    color: {c["primary_btn_fg"]} !important;
    border-radius: {s["radius_px"]}px !important;
    font-weight: 600 !important;
}}

/* Uniform action buttons & Stop/Delete buttons */
[class*="st-key-recording_"] button {{
    height: 40px !important;
    min-height: 40px !important;
    padding: 0 16px !important;
    display: inline-flex !important;
    align-items: center !important;
    justify-content: center !important;
    margin: 0 !important;
}}

[class*="st-key-recording_stop_btn"] button {{
    background-color: {c["stop_bg"]} !important;
    border-color: {c["stop_border"]} !important;
    color: {c["stop_fg"]} !important;
    border-radius: {s["radius_px"]}px !important;
    font-weight: 600 !important;
}}

[class*="st-key-recording_stop_btn"] button:hover {{
    filter: brightness(0.96);
}}

[class*="st-key-saved_delete_btn"] button {{
    background-color: {c["delete_bg"]} !important;
    border-color: {c["delete_border"]} !important;
    color: {c["delete_fg"]} !important;
}}

[class*="st-key-saved_delete_btn"] button:disabled {{
    opacity: 0.45 !important;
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

div:has(> [data-testid="stAlertContentWarning"]),
[data-testid="stAlert"]:has([data-testid="stAlertContentWarning"]) {{
    background-color: {c["warn_bg"]} !important;
    border-color: {c["warn_border"]} !important;
    color: {c["warn_fg"]} !important;
}}

div:has(> [data-testid="stAlertContentWarning"]) p,
div:has(> [data-testid="stAlertContentWarning"]) li,
[data-testid="stAlert"]:has([data-testid="stAlertContentWarning"]) p,
[data-testid="stAlert"]:has([data-testid="stAlertContentWarning"]) li,
[data-testid="stAlert"]:has([data-testid="stAlertContentWarning"]) svg {{
    color: {c["warn_fg"]} !important;
    fill: {c["warn_fg"]} !important;
}}

div:has(> [data-testid="stAlertContentError"]),
[data-testid="stAlert"]:has([data-testid="stAlertContentError"]) {{
    background-color: {c["err_bg"]} !important;
    border-color: {c["err_border"]} !important;
    color: {c["err_fg"]} !important;
}}

/* Expander */
[data-testid="stExpander"],
[data-testid="stExpander"] > details,
[data-testid="stExpander"] > details > summary,
[data-testid="stExpander"] > details > summary:hover,
[data-testid="stExpander"] > details > summary:focus,
[data-testid="stExpanderDetails"] {{
    background-color: {c["card_bg"]} !important;
    color: {c["text"]} !important;
}}

[data-testid="stExpander"] {{
    border: 1px solid {c["border"]} !important;
    border-radius: {s["radius_px"]}px !important;
    overflow: hidden;
}}

[data-testid="stExpander"] > details[open] > summary {{
    border-bottom: 1px solid {c["divider"]} !important;
}}

[data-testid="stExpander"] summary,
[data-testid="stExpander"] summary p {{
    color: {c["text"]} !important;
    font-weight: 600 !important;
}}

[data-testid="stExpander"] summary svg {{
    fill: {c["muted"]} !important;
    color: {c["muted"]} !important;
}}

[data-testid="stExpander"] summary {{
    padding: {s["gap_sm_px"]}px {s["card_padding_px"]}px !important;
}}

/* Dataframe fallback container (avoid nested outer scrollbars) */
[data-testid="stDataFrame"] {{
    border: 1px solid {c["border"]} !important;
    border-radius: {s["radius_px"]}px !important;
    background-color: {c["card_bg"]} !important;
    overflow: hidden !important;
    max-width: 100%;
}}

[data-testid="stDataFrame"] progress {{
    border-radius: 999px !important;
    overflow: hidden;
    height: 8px !important;
}}

[data-testid="stDataFrame"] progress::-webkit-progress-bar {{
    background-color: {c["progress_track"]} !important;
    border-radius: 999px !important;
}}

[data-testid="stDataFrame"] progress::-webkit-progress-value {{
    border-radius: 999px !important;
}}

.stCaption, [data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p {{
    color: {c["muted"]} !important;
    font-size: {t["body_px"] - 1}px !important;
}}

@media (max-width: 900px) {{
    [data-testid="stHorizontalBlock"] {{
        flex-wrap: wrap !important;
    }}
    [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
    [data-testid="stHorizontalBlock"] > [data-testid="column"] {{
        min-width: min(100%, 300px) !important;
        flex: 1 1 100% !important;
    }}
    [class*="st-key-nav_strip"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
    [class*="st-key-nav_strip"] [data-testid="stHorizontalBlock"] > [data-testid="column"] {{
        min-width: min(100%, 240px) !important;
        flex: 1 1 calc(50% - 8px) !important;
    }}
    .pl-metric-strip {{
        grid-template-columns: 1fr !important;
    }}
    .pl-metric-cell + .pl-metric-cell {{
        border-left: none !important;
        border-top: 1px solid {c["divider"]} !important;
    }}
    .pl-inline-label {{
        text-align: left !important;
    }}
}}

@media (max-width: 640px) {{
    .block-container {{
        padding-left: 16px !important;
        padding-right: 16px !important;
    }}
    [class*="st-key-nav_strip"] [data-testid="stHorizontalBlock"] > [data-testid="stColumn"],
    [class*="st-key-nav_strip"] [data-testid="stHorizontalBlock"] > [data-testid="column"] {{
        flex: 1 1 100% !important;
    }}
}}
</style>
"""


def build_nav_active_css(active_tab: str, theme_mode: str = "dark") -> str:
    """Return CSS highlighting the selected primary navigation card with the Current pill."""
    c = get_theme_palette(theme_mode)
    safe_tab = "".join(ch for ch in active_tab if ch.isalnum() or ch == "_")
    return f"""
<style>
[class*="st-key-nav_btn_{safe_tab}"] button {{
    background: {c["nav_active_bg"]} !important;
    border-color: {c["nav_active_border"]} !important;
}}
[class*="st-key-nav_btn_{safe_tab}"] button::after {{
    content: "Current";
    background: {c["nav_badge_bg"]};
    color: {c["nav_badge_fg"]};
    font-size: 11px;
    font-weight: 700;
    padding: 3px 9px;
    border-radius: 999px;
    line-height: 1.2;
    margin-left: 12px;
    flex-shrink: 0;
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
    theme_mode: str = "dark",
) -> dict[str, object]:
    """Return consistent Plotly card layout sourced from the active theme."""
    c = get_theme_palette(theme_mode)
    cc = get_chart_palette(theme_mode)
    t = TYPOGRAPHY
    yaxis_cfg: dict[str, object] = {
        "title": {
            "text": yaxis_title,
            "font": {"color": c["muted"], "size": t["label_px"]},
        },
        "gridcolor": cc["grid_h"],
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
            "bgcolor": cc["hover_bg"],
            "bordercolor": cc["hover_border"],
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
