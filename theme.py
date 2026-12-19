"""Theme stylesheet builder and job status badge colors."""
from __future__ import annotations

import atexit
import shutil
import tempfile
from pathlib import Path

from dlqueue import JobStatus

_ICON_DIR: Path | None = None
_ICON_FAILED = False


def _svg(body: str, size: int) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
        f'viewBox="0 0 {size} {size}">{body}</svg>'
    )


def _relative_luminance(hex_color: str) -> float:
    value = hex_color.lstrip("#")
    channels = [int(value[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast_ratio(foreground: str, background: str) -> float:
    """WCAG contrast ratio between two #rrggbb colors."""
    first = _relative_luminance(foreground)
    second = _relative_luminance(background)
    lighter, darker = max(first, second), min(first, second)
    return (lighter + 0.05) / (darker + 0.05)


def on_accent_for(accent: str) -> str:
    """Readable text/icon color on an accent background."""
    return "#ffffff" if contrast_ratio("#ffffff", accent) >= contrast_ratio("#111827", accent) else "#111827"


def _blend_over(rgba: str, base: str) -> str:
    """Blend an rgba(R, G, B, A) colour over a #rrggbb base colour (alpha 0-255)."""
    parts = rgba.removeprefix("rgba(").removesuffix(")").split(",")
    r, g, b = (float(v) for v in parts[:3])
    a = float(parts[3]) / 255
    base = base.lstrip("#")
    br, bg, bb = (int(base[i : i + 2], 16) for i in (0, 2, 4))
    out = tuple(round(c * a + bc * (1 - a)) for c, bc in ((r, br), (g, bg), (b, bb)))
    return f"#{out[0]:02x}{out[1]:02x}{out[2]:02x}"


def _icon_files(theme: str, arrow: str, check: str = "#ffffff") -> dict[str, str]:
    """Write the small SVG glyphs QSS needs (tick, radio dot, arrows) once; return name -> QSS url.

    QSS cannot draw a checkmark or an arrow by itself and has no data: URIs, so they live in a
    temp folder. Returns {} when that is not possible; the stylesheet then just omits the images.
    """
    global _ICON_DIR, _ICON_FAILED
    if _ICON_FAILED:
        return {}
    try:
        if _ICON_DIR is None:
            _ICON_DIR = Path(tempfile.mkdtemp(prefix="ytdl_icons_"))
            atexit.register(shutil.rmtree, _ICON_DIR, True)
        stroke = f'fill="none" stroke="{arrow}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"'
        files = {
            f"check_{theme}": _svg(
                f'<path d="M4.5 9.5 L7.8 12.6 L13.5 5.6" fill="none" stroke="{check}" '
                'stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>',
                18,
            ),
            f"radio_{theme}": _svg(f'<circle cx="9" cy="9" r="4" fill="{check}"/>', 18),
            f"down_{theme}": _svg(f'<path d="M2.5 4.5 L6 8 L9.5 4.5" {stroke}/>', 12),
            f"up_{theme}": _svg(f'<path d="M2.5 7.5 L6 4 L9.5 7.5" {stroke}/>', 12),
        }
        out: dict[str, str] = {}
        for name, content in files.items():
            path = _ICON_DIR / f"{name}.svg"
            if not path.exists():
                path.write_text(content, encoding="utf-8")
            out[name] = path.as_posix()
        out["check"] = out[f"check_{theme}"]
        out["radio"] = out[f"radio_{theme}"]
        return out
    except OSError:
        _ICON_FAILED = True
        return {}


THEMES: tuple[tuple[str, str], ...] = (
    ("dark", "Dark (Obsidian)"),
    ("light", "Light (Clean)"),
    ("slate_mist", "Slate Mist (Light)"),
    ("stone_paper", "Stone Paper (Light)"),
    ("sage_ash", "Sage Ash (Light)"),
    ("cloud_violet", "Cloud Violet (Light)"),
    ("midnight", "Midnight Slate"),
    ("aurora", "Aesthetic Aurora"),
    ("nordic", "Nordic Frost"),
    ("cyberpunk", "Cyberpunk Command"),
    ("ocean", "Ocean Depth"),
    ("forest", "Forest Gold"),
    ("rose", "Rose Nebula"),
    ("graphite_pro", "Graphite Pro"),
    ("emerald_studio", "Emerald Studio"),
    ("ivory_pro", "Ivory Pro (Light)"),
    ("sapphire_light", "Sapphire Light"),
)
THEME_KEYS: tuple[str, ...] = tuple(key for key, _ in THEMES)
LIGHT_THEMES: frozenset[str] = frozenset(
    {"light", "slate_mist", "stone_paper", "sage_ash", "cloud_violet", "ivory_pro", "sapphire_light"}
)


def normalize_theme(theme: str) -> str:
    """Return a valid theme key, falling back to 'dark'."""
    return theme if theme in THEME_KEYS else "dark"


def build_stylesheet(scale: int = 0, theme: str = "dark") -> str:
    """Build dark or light QSS dynamically scaled by `scale` points (-2 .. +6)."""
    base = 13 + scale
    title_sz = 21 + scale
    sub_sz = max(11, 12 + scale)
    sec_sz = 13 + scale
    dim_sz = max(11, 12 + scale)
    btn_sm_sz = max(11, 12 + scale)

    th = normalize_theme(theme)

    if th == "light":
        p = {
            "bg": "#f4f6fa",
            "card": "#ffffff",
            "job_card": "#f8fafc",
            "job_hover": "#e2e8f0",
            "border": "#cbd5e1",
            "border_soft": "#e2e8f0",
            "fg": "#0f172a",
            "title_fg": "#020617",
            "sec_fg": "#1e293b",
            "dim": "#475569",
            "empty": "#5a687d",
            "banner_bg": "#eef2ff",
            "banner_border": "#c7d2fe",
            "warn_bg": "#fef3c7",
            "warn_border": "#f59e0b",
            "warn_fg": "#92400e",
            "field": "#ffffff",
            "field_dis": "#f1f5f9",
            "btn": "#e2e8f0",
            "btn_hover": "#cbd5e1",
            "btn_press": "#94a3b8",
            "btn_dis": "#f1f5f9",
            "danger_bg": "#fee2e2",
            "danger_border": "#fca5a5",
            "danger_fg": "#991b1b",
            "danger_hover": "#fecaca",
            "bar_bg": "#e2e8f0",
            "scroll_bg": "#e2e8f0",
            "scroll_handle": "#94a3b8",
            "scroll_hover": "#64748b",
            "accent": "#b05348",
            "accent_hover": "#9a463c",
            "accent_press": "#843b32",
            "accent_light": "#d17a6e",
            "border_hover": "#94a3b8",
            "arrow": "#475569",
            "sel_bg": "rgba(176, 83, 72, 70)",
            "header_bg": "#e8ebef",
            "alt_row": "#f6f8fb",
        }
    elif th == "midnight":
        p = {
            "bg": "#0f1626",
            "card": "#16202f",
            "job_card": "#1c2333",
            "job_hover": "#252f44",
            "border": "#2a3347",
            "border_soft": "#21293b",
            "fg": "#e8edf5",
            "title_fg": "#ffffff",
            "sec_fg": "#bfdbfe",
            "dim": "#8d9ab2",
            "empty": "#8390a2",
            "banner_bg": "#1a2438",
            "banner_border": "#2d3f5e",
            "warn_bg": "#292214",
            "warn_border": "#7a5a22",
            "warn_fg": "#fbbf24",
            "field": "#0d1018",
            "field_dis": "#141925",
            "btn": "#232b3d",
            "btn_hover": "#2d374e",
            "btn_press": "#19202e",
            "btn_dis": "#1a202e",
            "danger_bg": "#331922",
            "danger_border": "#7f283a",
            "danger_fg": "#fda4af",
            "danger_hover": "#44202c",
            "bar_bg": "#0c0f17",
            "scroll_bg": "#0d1018",
            "scroll_handle": "#2a3347",
            "scroll_hover": "#3d4a66",
            "accent": "#326ed1",
            "accent_hover": "#2c61b8",
            "accent_press": "#26529d",
            "accent_light": "#60a5fa",
            "border_hover": "#3f4d6b",
            "arrow": "#8d9ab2",
            "sel_bg": "rgba(50, 110, 209, 95)",
            "header_bg": "#1e2638",
            "alt_row": "#141a26",
        }
    elif th == "aurora":
        p = {
            "bg": "#1b1229",
            "card": "#231a40",
            "job_card": "#291e45",
            "job_hover": "#322750",
            "border": "#332b4d",
            "border_soft": "#26203b",
            "fg": "#ece8f8",
            "title_fg": "#ffffff",
            "sec_fg": "#d8b4fe",
            "dim": "#9c92b8",
            "empty": "#8e85a9",
            "banner_bg": "#231c3a",
            "banner_border": "#42336b",
            "warn_bg": "#2b2114",
            "warn_border": "#7a5a22",
            "warn_fg": "#fbbf24",
            "field": "#0f0d18",
            "field_dis": "#171424",
            "btn": "#27213d",
            "btn_hover": "#342c52",
            "btn_press": "#1c182e",
            "btn_dis": "#1c182c",
            "danger_bg": "#361829",
            "danger_border": "#88254f",
            "danger_fg": "#f9a8d4",
            "danger_hover": "#471f36",
            "bar_bg": "#0d0b14",
            "scroll_bg": "#0f0d18",
            "scroll_handle": "#332b4d",
            "scroll_hover": "#4c4073",
            "accent": "#6d4df0",
            "accent_hover": "#5b3ee0",
            "accent_press": "#4c32c4",
            "accent_light": "#a78bfa",
            "border_hover": "#4f4378",
            "arrow": "#9c92b8",
            "sel_bg": "rgba(124, 92, 255, 100)",
            "header_bg": "#241e38",
            "alt_row": "#171324",
        }
    elif th == "nordic":
        p = {
            "bg": "#181f26",
            "card": "#1f2830",
            "job_card": "#232d36",
            "job_hover": "#2a353e",
            "border": "#303c46",
            "border_soft": "#252f37",
            "fg": "#e6edf2",
            "title_fg": "#f8fafc",
            "sec_fg": "#99f6e4",
            "dim": "#8fa3b0",
            "empty": "#7e909c",
            "banner_bg": "#1b282e",
            "banner_border": "#2d454d",
            "warn_bg": "#2b2315",
            "warn_border": "#7a5a22",
            "warn_fg": "#fbbf24",
            "field": "#111519",
            "field_dis": "#181e23",
            "btn": "#252f37",
            "btn_hover": "#303d47",
            "btn_press": "#1b2228",
            "btn_dis": "#1b2228",
            "danger_bg": "#331d21",
            "danger_border": "#7f2d38",
            "danger_fg": "#fda4af",
            "danger_hover": "#422429",
            "bar_bg": "#0f1317",
            "scroll_bg": "#111519",
            "scroll_handle": "#303c46",
            "scroll_hover": "#455663",
            "accent": "#2dd4bf",
            "accent_hover": "#14b8a6",
            "accent_press": "#0d9488",
            "accent_light": "#5eead4",
            "border_hover": "#465866",
            "arrow": "#8fa3b0",
            "sel_bg": "rgba(45, 212, 191, 85)",
            "header_bg": "#222b33",
            "alt_row": "#181e24",
        }
    elif th == "cyberpunk":
        p = {
            "bg": "#181009",
            "card": "#20170f",
            "job_card": "#241b12",
            "job_hover": "#2f261c",
            "border": "#38322a",
            "border_soft": "#29251f",
            "fg": "#f3efe6",
            "title_fg": "#ffffff",
            "sec_fg": "#fcd34d",
            "dim": "#a89f91",
            "empty": "#8c857b",
            "banner_bg": "#241d12",
            "banner_border": "#523d18",
            "warn_bg": "#2e220f",
            "warn_border": "#8a5a14",
            "warn_fg": "#fbbf24",
            "field": "#0d0c0b",
            "field_dis": "#161412",
            "btn": "#26221d",
            "btn_hover": "#332d26",
            "btn_press": "#1c1915",
            "btn_dis": "#1b1916",
            "danger_bg": "#36191a",
            "danger_border": "#852a2d",
            "danger_fg": "#fca5a5",
            "danger_hover": "#472122",
            "bar_bg": "#0c0b0a",
            "scroll_bg": "#0d0c0b",
            "scroll_handle": "#3d362d",
            "scroll_hover": "#574c3f",
            "accent": "#ae5f05",
            "accent_hover": "#995404",
            "accent_press": "#824704",
            "accent_light": "#f59e0b",
            "border_hover": "#574d40",
            "arrow": "#a89f91",
            "sel_bg": "rgba(174, 95, 5, 95)",
            "header_bg": "#231f1a",
            "alt_row": "#161412",
        }
    elif th == "ocean":
        p = {
            "bg": "#081222",
            "card": "#0e1d2e",
            "job_card": "#112439",
            "job_hover": "#1b344d",
            "border": "#223f59",
            "border_soft": "#193045",
            "fg": "#e6f4f8",
            "title_fg": "#ffffff",
            "sec_fg": "#5eead4",
            "dim": "#89a8ba",
            "empty": "#7690a0",
            "banner_bg": "#112c3b",
            "banner_border": "#1f4f66",
            "warn_bg": "#292214",
            "warn_border": "#7a5a22",
            "warn_fg": "#fbbf24",
            "field": "#08111a",
            "field_dis": "#0e1b29",
            "btn": "#182e42",
            "btn_hover": "#213e57",
            "btn_press": "#112233",
            "btn_dis": "#112130",
            "danger_bg": "#331924",
            "danger_border": "#822740",
            "danger_fg": "#fda4af",
            "danger_hover": "#452030",
            "bar_bg": "#070f17",
            "scroll_bg": "#08111a",
            "scroll_handle": "#24435e",
            "scroll_hover": "#345e82",
            "accent": "#0b7f76",
            "accent_hover": "#0a7068",
            "accent_press": "#085f58",
            "accent_light": "#2dd4bf",
            "border_hover": "#31587a",
            "arrow": "#89a8ba",
            "sel_bg": "rgba(11, 127, 118, 95)",
            "header_bg": "#152a3d",
            "alt_row": "#0e1c2a",
        }
    elif th == "forest":
        p = {
            "bg": "#0a1a12",
            "card": "#10211a",
            "job_card": "#14271c",
            "job_hover": "#1e3328",
            "border": "#2a4236",
            "border_soft": "#203329",
            "fg": "#edf2ee",
            "title_fg": "#ffffff",
            "sec_fg": "#bef264",
            "dim": "#8fa698",
            "empty": "#7b8e83",
            "banner_bg": "#1b2e23",
            "banner_border": "#30523f",
            "warn_bg": "#2b2313",
            "warn_border": "#7d5b1f",
            "warn_fg": "#facc15",
            "field": "#0b130f",
            "field_dis": "#121e18",
            "btn": "#1f3228",
            "btn_hover": "#2a4235",
            "btn_press": "#16241d",
            "btn_dis": "#16241d",
            "danger_bg": "#341a1d",
            "danger_border": "#802b34",
            "danger_fg": "#fda4af",
            "danger_hover": "#452226",
            "bar_bg": "#0a110d",
            "scroll_bg": "#0b130f",
            "scroll_handle": "#2e473a",
            "scroll_hover": "#406351",
            "accent": "#93680e",
            "accent_hover": "#815c0c",
            "accent_press": "#6e4e0a",
            "accent_light": "#e5b038",
            "border_hover": "#3d5e4d",
            "arrow": "#8fa698",
            "sel_bg": "rgba(147, 104, 14, 95)",
            "header_bg": "#1b2c23",
            "alt_row": "#131f19",
        }
    elif th == "rose":
        p = {
            "bg": "#1a0e1c",
            "card": "#261627",
            "job_card": "#2c1b2e",
            "job_hover": "#362338",
            "border": "#422a45",
            "border_soft": "#312033",
            "fg": "#f5eaf0",
            "title_fg": "#ffffff",
            "sec_fg": "#f9a8d4",
            "dim": "#ad8fa0",
            "empty": "#98828f",
            "banner_bg": "#2d182b",
            "banner_border": "#572c52",
            "warn_bg": "#2e2115",
            "warn_border": "#7a5a22",
            "warn_fg": "#fbbf24",
            "field": "#120c13",
            "field_dis": "#1c121e",
            "btn": "#2e1e30",
            "btn_hover": "#3d2840",
            "btn_press": "#211524",
            "btn_dis": "#211524",
            "danger_bg": "#3b1723",
            "danger_border": "#8c2643",
            "danger_fg": "#fda4af",
            "danger_hover": "#4d1e2e",
            "bar_bg": "#100a11",
            "scroll_bg": "#120c13",
            "scroll_handle": "#472d4a",
            "scroll_hover": "#633f66",
            "accent": "#d9265a",
            "accent_hover": "#be1d4d",
            "accent_press": "#9f163f",
            "accent_light": "#f45d86",
            "border_hover": "#613d66",
            "arrow": "#ad8fa0",
            "sel_bg": "rgba(217, 38, 90, 95)",
            "header_bg": "#291b2b",
            "alt_row": "#1c121e",
        }
    elif th == "slate_mist":
        p = {
            "bg": "#d8e0ec",
            "card": "#e9eff7",
            "job_card": "#e6ebf3",
            "job_hover": "#d5dde9",
            "border": "#bac4d4",
            "border_soft": "#cdd6e3",
            "fg": "#0f172a",
            "title_fg": "#020617",
            "sec_fg": "#1e3a8a",
            "dim": "#475569",
            "empty": "#515e70",
            "banner_bg": "#dce6f7",
            "banner_border": "#b5c9eb",
            "warn_bg": "#f7ebc8",
            "warn_border": "#d99b26",
            "warn_fg": "#78490a",
            "field": "#e4e9f1",
            "field_dis": "#d8dfe9",
            "btn": "#d5dde9",
            "btn_hover": "#c6d1e0",
            "btn_press": "#b3c0d4",
            "btn_dis": "#dfe5ee",
            "danger_bg": "#f8d7da",
            "danger_border": "#e5a3a9",
            "danger_fg": "#9b1c1c",
            "danger_hover": "#f2c2c7",
            "bar_bg": "#cbd5e1",
            "scroll_bg": "#d5dde9",
            "scroll_handle": "#9aa7ba",
            "scroll_hover": "#7a899e",
            "accent": "#2563eb",
            "accent_hover": "#1d4ed8",
            "accent_press": "#1e40af",
            "accent_light": "#60a5fa",
            "border_hover": "#8f9eb5",
            "arrow": "#475569",
            "sel_bg": "rgba(37, 99, 235, 65)",
            "header_bg": "#d8e0ec",
            "alt_row": "#e6ebf3",
        }
    elif th == "stone_paper":
        p = {
            "bg": "#ded4c3",
            "card": "#eee7d8",
            "job_card": "#e8e1d2",
            "job_hover": "#d6cdbd",
            "border": "#c5beb3",
            "border_soft": "#d6d0c6",
            "fg": "#292524",
            "title_fg": "#1c1917",
            "sec_fg": "#7c2d12",
            "dim": "#57534e",
            "empty": "#5c5752",
            "banner_bg": "#ece3d5",
            "banner_border": "#d4c3aa",
            "warn_bg": "#f5e6c4",
            "warn_border": "#d4972a",
            "warn_fg": "#78460a",
            "field": "#e9e5de",
            "field_dis": "#ddd8d0",
            "btn": "#dad4ca",
            "btn_hover": "#ccc5b9",
            "btn_press": "#bcb4a6",
            "btn_dis": "#e3ded6",
            "danger_bg": "#f6d7d7",
            "danger_border": "#e2a4a4",
            "danger_fg": "#9b1c1c",
            "danger_hover": "#efc2c2",
            "bar_bg": "#d1cac0",
            "scroll_bg": "#dad4ca",
            "scroll_handle": "#a69e92",
            "scroll_hover": "#877f73",
            "accent": "#b85038",
            "accent_hover": "#9e432e",
            "accent_press": "#853624",
            "accent_light": "#d97862",
            "border_hover": "#9e9689",
            "arrow": "#57534e",
            "sel_bg": "rgba(184, 80, 56, 65)",
            "header_bg": "#ddd7ce",
            "alt_row": "#eae6df",
        }
    elif th == "sage_ash":
        p = {
            "bg": "#dce5e2",
            "card": "#ebf1ef",
            "job_card": "#e4ece9",
            "job_hover": "#d1deda",
            "border": "#b5c7c2",
            "border_soft": "#cad9d4",
            "fg": "#0f2421",
            "title_fg": "#041614",
            "sec_fg": "#115e59",
            "dim": "#42615c",
            "empty": "#4d6561",
            "banner_bg": "#d2e8e3",
            "banner_border": "#a4cfc5",
            "warn_bg": "#f6ebc6",
            "warn_border": "#d69a29",
            "warn_fg": "#78490a",
            "field": "#e3ebe8",
            "field_dis": "#d6e0dd",
            "btn": "#d1deda",
            "btn_hover": "#c0d1cc",
            "btn_press": "#adc2bc",
            "btn_dis": "#dce6e3",
            "danger_bg": "#f8d7da",
            "danger_border": "#e5a3a9",
            "danger_fg": "#9b1c1c",
            "danger_hover": "#f2c2c7",
            "bar_bg": "#c4d6d1",
            "scroll_bg": "#d1deda",
            "scroll_handle": "#8fa8a1",
            "scroll_hover": "#6e8a82",
            "accent": "#0b7e74",
            "accent_hover": "#0a6f66",
            "accent_press": "#085e57",
            "accent_light": "#2dd4bf",
            "border_hover": "#87a39b",
            "arrow": "#42615c",
            "sel_bg": "rgba(11, 126, 116, 65)",
            "header_bg": "#d4e1dd",
            "alt_row": "#e4ece9",
        }
    elif th == "cloud_violet":
        p = {
            "bg": "#d8cde9",
            "card": "#e7def5",
            "job_card": "#dfd7f1",
            "job_hover": "#cfc4e6",
            "border": "#c2bbd4",
            "border_soft": "#d4cee3",
            "fg": "#1e1633",
            "title_fg": "#120c21",
            "sec_fg": "#4c1d95",
            "dim": "#584f70",
            "empty": "#59536b",
            "banner_bg": "#e1daf5",
            "banner_border": "#c2b5e8",
            "warn_bg": "#f6ebc8",
            "warn_border": "#d69a29",
            "warn_fg": "#78490a",
            "field": "#e8e5f0",
            "field_dis": "#dcd8e6",
            "btn": "#d8d3e6",
            "btn_hover": "#c8c1db",
            "btn_press": "#b6add0",
            "btn_dis": "#e2dfeb",
            "danger_bg": "#f8d7da",
            "danger_border": "#e5a3a9",
            "danger_fg": "#9b1c1c",
            "danger_hover": "#f2c2c7",
            "bar_bg": "#cdc6de",
            "scroll_bg": "#d8d3e6",
            "scroll_handle": "#9d94b5",
            "scroll_hover": "#7f7599",
            "accent": "#6344eb",
            "accent_hover": "#5234d4",
            "accent_press": "#4327b8",
            "accent_light": "#8b72f5",
            "border_hover": "#998eb5",
            "arrow": "#584f70",
            "sel_bg": "rgba(99, 68, 235, 65)",
            "header_bg": "#dbd6e8",
            "alt_row": "#e9e6f2",
        }
    elif th == "graphite_pro":
        p = {
            "bg": "#101418", "card": "#171d24", "job_card": "#1b232d", "job_hover": "#263241",
            "border": "#2c3947", "border_soft": "#222d39", "fg": "#eef4fb", "title_fg": "#ffffff",
            "sec_fg": "#bfdbfe", "dim": "#9fb0c3", "empty": "#718399", "banner_bg": "#162233",
            "banner_border": "#2b4563", "warn_bg": "#2b2113", "warn_border": "#7a5a22", "warn_fg": "#fbbf24",
            "field": "#0c1015", "field_dis": "#141b23", "btn": "#232f3d", "btn_hover": "#2d3d50",
            "btn_press": "#18222e", "btn_dis": "#19222c", "danger_bg": "#331922", "danger_border": "#7f283a",
            "danger_fg": "#fda4af", "danger_hover": "#44202c", "bar_bg": "#0a0e13", "scroll_bg": "#0c1015",
            "scroll_handle": "#2c3947", "scroll_hover": "#40536a", "accent": "#2563eb", "accent_hover": "#1d4ed8",
            "accent_press": "#1e40af", "accent_light": "#60a5fa", "border_hover": "#465b73", "arrow": "#9fb0c3",
            "sel_bg": "rgba(37, 99, 235, 95)", "header_bg": "#202b38", "alt_row": "#141b23",
        }
    elif th == "emerald_studio":
        p = {
            "bg": "#0d1512", "card": "#14201b", "job_card": "#18261f", "job_hover": "#22352a",
            "border": "#2a4034", "border_soft": "#203329", "fg": "#ecf7f0", "title_fg": "#ffffff",
            "sec_fg": "#a7f3d0", "dim": "#9db8a9", "empty": "#6f8a7b", "banner_bg": "#16281f",
            "banner_border": "#2d4d3a", "warn_bg": "#2b2113", "warn_border": "#7a5a22", "warn_fg": "#fbbf24",
            "field": "#0a100d", "field_dis": "#121b16", "btn": "#203329", "btn_hover": "#2a4235",
            "btn_press": "#16241b", "btn_dis": "#17241c", "danger_bg": "#331d21", "danger_border": "#7f2d38",
            "danger_fg": "#fda4af", "danger_hover": "#422429", "bar_bg": "#090f0c", "scroll_bg": "#0a100d",
            "scroll_handle": "#2a4034", "scroll_hover": "#3d5a4a", "accent": "#047857", "accent_hover": "#065f46",
            "accent_press": "#064e3b", "accent_light": "#34d399", "border_hover": "#476653", "arrow": "#9db8a9",
            "sel_bg": "rgba(4, 120, 87, 95)", "header_bg": "#1d2c24", "alt_row": "#111b16",
        }
    elif th == "ivory_pro":
        p = {
            "bg": "#f7f3ec", "card": "#fffdf8", "job_card": "#fbf7ef", "job_hover": "#eee5d6",
            "border": "#d8cbb8", "border_soft": "#e8ddcb", "fg": "#292524", "title_fg": "#1c1917",
            "sec_fg": "#7c2d12", "dim": "#6b5f52", "empty": "#6b5f52", "banner_bg": "#fff7ed",
            "banner_border": "#fed7aa", "warn_bg": "#fef3c7", "warn_border": "#f59e0b", "warn_fg": "#92400e",
            "field": "#ffffff", "field_dis": "#f3ede2", "btn": "#eee5d6", "btn_hover": "#e2d3bd",
            "btn_press": "#cdb99c", "btn_dis": "#f3ede2", "danger_bg": "#fee2e2", "danger_border": "#fca5a5",
            "danger_fg": "#991b1b", "danger_hover": "#fecaca", "bar_bg": "#e8ddcb", "scroll_bg": "#eee5d6",
            "scroll_handle": "#b8a58c", "scroll_hover": "#8a7c6d", "accent": "#9a3412", "accent_hover": "#7c2d12",
            "accent_press": "#651f0d", "accent_light": "#c2410c", "border_hover": "#b8a58c", "arrow": "#6b5f52",
            "sel_bg": "rgba(154, 52, 18, 65)", "header_bg": "#eee5d6", "alt_row": "#fbf7ef",
        }
    elif th == "sapphire_light":
        p = {
            "bg": "#eef5ff", "card": "#ffffff", "job_card": "#f5f9ff", "job_hover": "#dbeafe",
            "border": "#bfdbfe", "border_soft": "#dbeafe", "fg": "#0f2a4a", "title_fg": "#082f5f",
            "sec_fg": "#1d4ed8", "dim": "#47617f", "empty": "#47617f", "banner_bg": "#eff6ff",
            "banner_border": "#bfdbfe", "warn_bg": "#fef3c7", "warn_border": "#f59e0b", "warn_fg": "#92400e",
            "field": "#ffffff", "field_dis": "#eaf2fd", "btn": "#dbeafe", "btn_hover": "#bfdbfe",
            "btn_press": "#93c5fd", "btn_dis": "#eaf2fd", "danger_bg": "#fee2e2", "danger_border": "#fca5a5",
            "danger_fg": "#991b1b", "danger_hover": "#fecaca", "bar_bg": "#dbeafe", "scroll_bg": "#dbeafe",
            "scroll_handle": "#93b8e8", "scroll_hover": "#5b8fd6", "accent": "#1d4ed8", "accent_hover": "#1e40af",
            "accent_press": "#1e3a8a", "accent_light": "#3b82f6", "border_hover": "#93b8e8", "arrow": "#47617f",
            "sel_bg": "rgba(29, 78, 216, 65)", "header_bg": "#dbeafe", "alt_row": "#f5f9ff",
        }
    else:
        p = {
            "bg": "#232222",
            "card": "#2c2b2b",
            "job_card": "#302f2f",
            "job_hover": "#5a5757",
            "border": "#4a4747",
            "border_soft": "#3b3939",
            "fg": "#e6e6e3",
            "title_fg": "#f7f7f4",
            "sec_fg": "#e4d6ba",
            "dim": "#a9a7a2",
            "empty": "#989692",
            "banner_bg": "#33312f",
            "banner_border": "#4d4a46",
            "warn_bg": "#2f2619",
            "warn_border": "#7a5a22",
            "warn_fg": "#eebf00",
            "field": "#1f1e1e",
            "field_dis": "#272626",
            "btn": "#383636",
            "btn_hover": "#464343",
            "btn_press": "#2a2828",
            "btn_dis": "#2a2929",
            "danger_bg": "#3a2523",
            "danger_border": "#7a3a35",
            "danger_fg": "#f4a79d",
            "danger_hover": "#4a2d2a",
            "bar_bg": "#1b1a1a",
            "scroll_bg": "#1f1e1e",
            "scroll_handle": "#4a4747",
            "scroll_hover": "#625e5e",
            "accent": "#b05348",
            "accent_hover": "#9a463c",
            "accent_press": "#843b32",
            "accent_light": "#d17a6e",
            "border_hover": "#6a6666",
            "arrow": "#a9a7a2",
            "sel_bg": "rgba(176, 83, 72, 110)",
            "header_bg": "#4a4d4f",
            "alt_row": "#292828",
        }

    p["on_accent"] = on_accent_for(p["accent"])
    # Selected-row text: the selection tint is pale on light themes and dark on
    # dark ones, so neither white nor dark text is right everywhere — pick the
    # one that reads better on the tint as blended over both row backgrounds
    # (field and alt_row). White on the pale tint is ~1.5:1 and unreadable;
    # nordic's dark on-accent was likewise unreadable on its teal tint.
    _sel_bgs = (_blend_over(p["sel_bg"], p["field"]), _blend_over(p["sel_bg"], p["alt_row"]))
    p["sel_fg"] = max(
        (p["title_fg"], p["on_accent"]),
        key=lambda fg: min(contrast_ratio(fg, bg) for bg in _sel_bgs),
    )
    icons = _icon_files(th, p["arrow"], p["on_accent"])

    def img(selector: str, name: str) -> str:
        return f'{selector} {{ image: url("{icons[name]}"); }}\n' if name in icons else ""
    check_css = img("QCheckBox::indicator:checked", "check")
    radio_css = img("QRadioButton::indicator:checked", "radio")
    list_check_css = img("QListWidget::indicator:checked", "check")
    down_css = (
        img("QComboBox::down-arrow", f"down_{th}")
        + img("QSpinBox::down-arrow", f"down_{th}")
        + img("QDateEdit::down-arrow", f"down_{th}")
        + img("QTimeEdit::down-arrow", f"down_{th}")
    )
    up_css = img("QSpinBox::up-arrow", f"up_{th}") + img("QTimeEdit::up-arrow", f"up_{th}")

    return f"""
QMainWindow, QWidget#Root, QDialog {{
    background-color: {p["bg"]};
    color: {p["fg"]};
    font-family: "Segoe UI", "Inter", "Ubuntu", "DejaVu Sans", sans-serif;
    font-size: {base}px;
}}

QFrame#Card {{
    background-color: {p["card"]};
    border: 1px solid {p["border"]};
    border-radius: 12px;
}}

QFrame#WarnBanner {{
    background-color: {p["warn_bg"]};
    border: 1px solid {p["warn_border"]};
    border-radius: 10px;
}}

QLabel {{
    color: {p["fg"]};
    background: transparent;
}}
QLabel#Title {{
    font-size: {title_sz}px;
    font-weight: 700;
    color: {p["title_fg"]};
}}
QLabel#Subtitle {{
    font-size: {sub_sz}px;
    color: {p["dim"]};
}}
QLabel#SectionTitle {{
    font-size: {sec_sz}px;
    font-weight: 700;
    color: {p["sec_fg"]};
}}
QLabel#Dim {{
    font-size: {dim_sz}px;
    color: {p["dim"]};
}}
QLabel#WarnText {{
    font-size: {dim_sz}px;
    color: {p["warn_fg"]};
    font-weight: 600;
}}
QLabel#InfoBanner {{
    background-color: {p["banner_bg"]};
    border: 1px solid {p["banner_border"]};
    border-radius: 8px;
    padding: 8px 12px;
    color: {p["fg"]};
    font-size: {base}px;
}}
QLabel#EmptyState {{
    color: {p["empty"]};
    font-size: {base + 1}px;
    padding: 36px;
}}
QLabel#ThumbPreview {{
    border-radius: 6px;
    border: 1px solid {p["border"]};
    background-color: {p["bar_bg"]};
}}

QLineEdit, QComboBox, QSpinBox, QDateEdit, QTimeEdit, QPlainTextEdit {{
    background-color: {p["field"]};
    color: {p["title_fg"]};
    border: 1px solid {p["border"]};
    border-radius: 8px;
    padding: 8px 12px;
    font-size: {base}px;
    selection-background-color: {p["accent"]};
}}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDateEdit:hover, QTimeEdit:hover, QPlainTextEdit:hover {{
    border: 1px solid {p["border_hover"]};
}}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDateEdit:focus, QTimeEdit:focus, QPlainTextEdit:focus {{
    border: 1px solid {p["accent"]};
}}
QComboBox:disabled, QLineEdit:disabled, QSpinBox:disabled, QDateEdit:disabled, QTimeEdit:disabled {{
    background-color: {p["field_dis"]};
    color: {p["empty"]};
}}
QComboBox {{
    padding-right: 30px;
}}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: center right;
    border: none;
    width: 28px;
}}
{down_css}QComboBox QAbstractItemView, QListView, QTreeView {{
    background-color: {p["card"]};
    color: {p["title_fg"]};
    border: 1px solid {p["border"]};
    selection-background-color: {p["accent"]};
    selection-color: {p["on_accent"]};
    outline: 0;
}}
QComboBox QAbstractItemView::item {{
    padding: 6px 10px;
    min-height: 22px;
}}

QSpinBox, QDateEdit, QTimeEdit {{
    padding-right: 30px;
}}
QSpinBox::up-button, QTimeEdit::up-button {{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 22px;
    border-left: 1px solid {p["border"]};
    border-top-right-radius: 7px;
    background: transparent;
}}
QSpinBox::down-button, QTimeEdit::down-button {{
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 22px;
    border-left: 1px solid {p["border"]};
    border-bottom-right-radius: 7px;
    background: transparent;
}}
QSpinBox::up-button:hover, QSpinBox::down-button:hover,
QTimeEdit::up-button:hover, QTimeEdit::down-button:hover {{
    background-color: {p["btn_hover"]};
}}
QDateEdit::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: center right;
    border: none;
    border-left: 1px solid {p["border"]};
    width: 24px;
}}
QDateEdit::drop-down:hover {{
    background-color: {p["btn_hover"]};
}}
{up_css}
QPushButton {{
    background-color: {p["btn"]};
    color: {p["title_fg"]};
    border: 1px solid {p["border"]};
    border-radius: 8px;
    padding: 8px 15px;
    font-size: {base}px;
    font-weight: 600;
}}
QPushButton:hover {{
    background-color: {p["btn_hover"]};
}}
QPushButton:pressed {{
    background-color: {p["btn_press"]};
}}
QPushButton:disabled {{
    background-color: {p["btn_dis"]};
    color: {p["empty"]};
}}
QPushButton:focus, QComboBox:focus, QSpinBox:focus, QDateEdit:focus, QTimeEdit:focus, QCheckBox:focus {{
    border: 1px solid {p["accent"]};
    outline: none;
}}

QPushButton#Primary {{
    background-color: {p["accent"]};
    border: 1px solid {p["accent"]};
    color: {p["on_accent"]};
    padding: 9px 20px;
}}
QPushButton#Primary:hover {{
    background-color: {p["accent_hover"]};
    border-color: {p["accent_hover"]};
}}
QPushButton#Primary:pressed {{
    background-color: {p["accent_press"]};
}}

QPushButton#Primary:disabled {{
    background-color: {p["btn_dis"]};
    border-color: {p["border"]};
    color: {p["empty"]};
}}

QPushButton#DangerSmall {{
    background-color: {p["danger_bg"]};
    border: 1px solid {p["danger_border"]};
    color: {p["danger_fg"]};
    padding: 5px 12px;
    font-size: {btn_sm_sz}px;
}}
QPushButton#DangerSmall:hover {{
    background-color: {p["danger_hover"]};
}}

QPushButton#SmallBtn {{
    padding: 5px 12px;
    font-size: {btn_sm_sz}px;
}}

QCheckBox, QRadioButton {{
    spacing: 8px;
    color: {p["fg"]};
    font-size: {base}px;
}}
QCheckBox::indicator {{
    width: 18px;
    height: 18px;
    border-radius: 5px;
    border: 1px solid {p["border"]};
    background-color: {p["field"]};
}}
QCheckBox::indicator:hover {{
    border-color: {p["accent"]};
}}
QCheckBox::indicator:checked {{
    background-color: {p["accent"]};
    border-color: {p["accent"]};
}}
{check_css}QCheckBox::indicator:disabled {{
    background-color: {p["field_dis"]};
    border-color: {p["border_soft"]};
}}
QRadioButton::indicator {{
    width: 18px;
    height: 18px;
    border-radius: 9px;
    border: 1px solid {p["border"]};
    background-color: {p["field"]};
}}
QRadioButton::indicator:hover {{
    border-color: {p["accent"]};
}}
QRadioButton::indicator:checked {{
    background-color: {p["accent"]};
    border-color: {p["accent"]};
}}
{radio_css}QRadioButton::indicator:disabled {{
    background-color: {p["field_dis"]};
    border-color: {p["border_soft"]};
}}
QRadioButton::indicator:checked:disabled {{
    background-color: {p["border_hover"]};
    border-color: {p["border_hover"]};
}}
QCheckBox:disabled, QRadioButton:disabled {{
    color: {p["empty"]};
}}

QListWidget {{
    background: transparent;
    border: none;
    padding: 0px;
    outline: 0;
}}
QListWidget::item {{
    padding: 6px 8px;
    margin: 2px 6px 2px 0px;
    border: 1px solid {p["border_soft"]};
    border-radius: 6px;
    background-color: {p["job_card"]};
    color: {p["fg"]};
}}
QListWidget::item:hover {{
    border: 1px solid {p["job_hover"]};
    background-color: {p["btn"]};
}}
QListWidget::indicator {{
    width: 18px;
    height: 18px;
    border-radius: 5px;
    border: 1px solid {p["border_hover"]};
    background-color: {p["card"]};
}}
QListWidget::indicator:hover {{
    border-color: {p["accent"]};
}}
QListWidget::indicator:checked {{
    background-color: {p["accent"]};
    border-color: {p["accent"]};
}}
{list_check_css}
QProgressBar {{
    background-color: {p["bar_bg"]};
    border: 1px solid {p["border"]};
    border-radius: 6px;
    height: 10px;
    text-align: center;
}}
QProgressBar::chunk {{
    background-color: qlineargradient(x1: 0, y1: 0, x2: 1, y2: 0,
        stop: 0 {p["accent"]}, stop: 1 {p["accent_light"]});
    border-radius: 5px;
}}
QProgressBar[state="done"]::chunk {{
    background-color: #10b981;
}}
QProgressBar[state="failed"]::chunk {{
    background-color: #d6455d;
}}
QProgressBar[state="cancelled"]::chunk {{
    background-color: #f59e0b;
}}

QTabWidget::pane {{
    border: 1px solid {p["border"]};
    border-radius: 10px;
    background-color: {p["card"]};
    padding: 8px;
}}
QTabBar::tab {{
    background-color: {p["btn"]};
    color: {p["dim"]};
    border: 1px solid {p["border"]};
    border-bottom: none;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    padding: 8px 16px;
    margin-right: 4px;
    font-weight: 600;
}}
QTabBar::tab:hover {{
    color: {p["title_fg"]};
}}
QTabBar::tab:selected {{
    background-color: {p["card"]};
    color: {p["title_fg"]};
    border-bottom: 2px solid {p["accent"]};
}}
QTextBrowser {{
    background-color: {p["card"]};
    color: {p["fg"]};
    border: none;
    padding: 10px;
}}

QScrollArea {{
    border: none;
    background: transparent;
}}
QScrollBar:vertical {{
    background: {p["scroll_bg"]};
    width: 10px;
    border-radius: 5px;
}}
QScrollBar::handle:vertical {{
    background: {p["scroll_handle"]};
    border-radius: 5px;
    min-height: 30px;
}}
QScrollBar::handle:vertical:hover {{
    background: {p["scroll_hover"]};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: none;
}}
QScrollBar:horizontal {{
    background: {p["scroll_bg"]};
    height: 10px;
    border-radius: 5px;
}}
QScrollBar::handle:horizontal {{
    background: {p["scroll_handle"]};
    border-radius: 5px;
    min-width: 30px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {p["scroll_hover"]};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}

QMenu {{
    background-color: {p["card"]};
    color: {p["fg"]};
    border: 1px solid {p["border"]};
    border-radius: 8px;
    padding: 6px;
}}
QMenu::item {{
    padding: 7px 26px 7px 14px;
    border-radius: 6px;
}}
QMenu::item:selected {{
    background-color: {p["btn_hover"]};
    color: {p["title_fg"]};
}}
QMenu::item:disabled {{
    color: {p["empty"]};
}}
QMenu::separator {{
    height: 1px;
    background: {p["border_soft"]};
    margin: 5px 8px;
}}

QToolTip {{
    background-color: {p["card"]};
    color: {p["fg"]};
    border: 1px solid {p["border"]};
    border-radius: 6px;
    padding: 6px 10px;
    font-size: {dim_sz}px;
}}

QFrame#Separator {{
    background-color: {p["border_soft"]};
    border: none;
    min-height: 1px;
    max-height: 1px;
}}
QTreeWidget#Queue {{
    background-color: {p["field"]};
    alternate-background-color: {p["alt_row"]};
    border: 1px solid {p["border"]};
    border-radius: 8px;
    outline: 0;
    font-size: {base}px;
    color: {p["fg"]};
}}
QTreeWidget#Queue::item {{
    padding: 6px 8px;
    border: none;
}}
QTreeWidget#Queue::item:hover {{
    background-color: {p["btn_hover"]};
}}
QTreeWidget#Queue::item:selected {{
    background-color: {p["sel_bg"]};
    color: {p["sel_fg"]};
}}
QHeaderView::section {{
    background-color: {p["header_bg"]};
    color: {p["title_fg"]};
    padding: 6px 8px;
    border: none;
    border-right: 1px solid {p["border"]};
    font-weight: 600;
}}
QProgressBar#OverallBar {{
    min-height: 20px;
    max-height: 20px;
    text-align: center;
    color: {p["title_fg"]};
    font-size: {dim_sz}px;
    font-weight: 600;
}}
QPlainTextEdit#Output {{
    font-family: "Cascadia Mono", "Consolas", "DejaVu Sans Mono", monospace;
    font-size: {dim_sz}px;
    color: {p["fg"]};
    background-color: {p["field"]};
    border: 1px solid {p["border"]};
    border-radius: 8px;
    padding: 8px;
}}
QLabel#Details {{
    color: {p["dim"]};
    font-size: {dim_sz}px;
    padding: 2px 4px;
}}
QLabel#SubSection {{
    font-size: {dim_sz}px;
    font-weight: 700;
    color: {p["dim"]};
}}
"""


STATUS_STYLES = {
    JobStatus.PENDING: ("PENDING", "#94a3b8", "#1e293b"),
    JobStatus.RUNNING: ("DOWNLOADING", "#38bdf8", "#0c2d48"),
    JobStatus.PAUSED: ("PAUSED", "#c084fc", "#2e1065"),
    JobStatus.HELD: ("ON HOLD", "#9ca3af", "#262626"),
    JobStatus.SCHEDULED: ("SCHEDULED", "#fbbf24", "#3b2a0a"),
    JobStatus.DONE: ("COMPLETED", "#34d399", "#063b2d"),
    JobStatus.FAILED: ("FAILED", "#fb7185", "#3f121d"),
    JobStatus.CANCELLED: ("CANCELLED", "#fbbf24", "#3b2a0a"),
}


STATUS_STYLES_LIGHT = {
    JobStatus.PENDING: ("PENDING", "#475569", "#e2e8f0"),
    JobStatus.RUNNING: ("DOWNLOADING", "#0369a1", "#e0f2fe"),
    JobStatus.PAUSED: ("PAUSED", "#7e22ce", "#f3e8ff"),
    JobStatus.HELD: ("ON HOLD", "#475569", "#f1f5f9"),
    JobStatus.SCHEDULED: ("SCHEDULED", "#92400e", "#fef3c7"),
    JobStatus.DONE: ("COMPLETED", "#047857", "#d1fae5"),
    JobStatus.FAILED: ("FAILED", "#be123c", "#ffe4e6"),
    JobStatus.CANCELLED: ("CANCELLED", "#b45309", "#fef3c7"),
}


def status_style(status: JobStatus, theme: str = "dark") -> tuple[str, str, str]:
    """(label, fg, bg) for a job status badge in the given theme."""
    table = STATUS_STYLES_LIGHT if normalize_theme(theme) in LIGHT_THEMES else STATUS_STYLES
    return table[status]


# Queue-table colours: the progress cell is painted by a delegate, which QSS cannot reach.
TABLE_COLORS = {
    "dark": {"track": "#1b1a1a", "text": "#f7f7f4"},
    "light": {"track": "#dfe4ea", "text": "#0f172a"},
    "slate_mist": {"track": "#cbd5e1", "text": "#0f172a"},
    "stone_paper": {"track": "#d1cac0", "text": "#292524"},
    "sage_ash": {"track": "#c4d6d1", "text": "#0f2421"},
    "cloud_violet": {"track": "#cdc6de", "text": "#1e1633"},
    "midnight": {"track": "#0c0f17", "text": "#f8fafc"},
    "aurora": {"track": "#0d0b14", "text": "#f5f3ff"},
    "nordic": {"track": "#0f1317", "text": "#f8fafc"},
    "cyberpunk": {"track": "#0c0b0a", "text": "#f3efe6"},
    "ocean": {"track": "#070f17", "text": "#e6f4f8"},
    "forest": {"track": "#0a110d", "text": "#edf2ee"},
    "rose": {"track": "#100a11", "text": "#f5eaf0"},
    "graphite_pro": {"track": "#0a0e13", "text": "#eef4fb"},
    "emerald_studio": {"track": "#090f0c", "text": "#ecf7f0"},
    "ivory_pro": {"track": "#e8ddcb", "text": "#292524"},
    "sapphire_light": {"track": "#dbeafe", "text": "#0f2a4a"},
}

_PROGRESS_FILL = {
    JobStatus.PENDING: "#94a3b8",
    JobStatus.RUNNING: "#b05348",
    JobStatus.PAUSED: "#c084fc",
    JobStatus.HELD: "#6b7280",
    JobStatus.SCHEDULED: "#d97706",
    JobStatus.DONE: "#10b981",
    JobStatus.FAILED: "#d6455d",
    JobStatus.CANCELLED: "#f59e0b",
}


def progress_fill(status: JobStatus) -> str:
    """Colour of the progress bar drawn in the queue table for a job in `status`."""
    return _PROGRESS_FILL[status]
