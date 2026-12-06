import re

from dlqueue import JobStatus
from theme import STATUS_STYLES, STATUS_STYLES_LIGHT, build_stylesheet, status_style


def test_every_status_has_dark_and_light_style():
    for st in JobStatus:
        assert st in STATUS_STYLES and st in STATUS_STYLES_LIGHT
        assert status_style(st, "dark") != status_style(st, "light")
        assert status_style(st, "dark")[0] == status_style(st, "light")[0]  # same label


def test_queue_table_follows_font_scale():
    def size(css, sel):
        return int(re.search(sel + r" \{[^}]*font-size: (\d+)px", css).group(1))

    small, big = build_stylesheet(0), build_stylesheet(4)
    assert size(big, r"QTreeWidget#Queue") == size(small, r"QTreeWidget#Queue") + 4


def test_thumb_preview_is_theme_aware():
    assert build_stylesheet(0, "dark") != build_stylesheet(0, "light")
    assert "QLabel#ThumbPreview" in build_stylesheet(0, "light")


def test_stylesheet_covers_menu_tooltip_and_horizontal_scrollbar():
    for theme in ("dark", "light"):
        css = build_stylesheet(0, theme)
        for sel in ("QMenu {", "QToolTip {", "QScrollBar:horizontal", "QSpinBox::up-button", "QFrame#Separator"):
            assert sel in css
        assert css.count("{") == css.count("}")


def test_checkbox_tick_and_arrows_reference_existing_icon_files():
    from pathlib import Path

    css = build_stylesheet(0, "dark")
    paths = re.findall(r'image: url\("([^"]+)"\)', css)
    assert paths, "icons could not be written; checkbox would have no tick"
    assert all(Path(p).is_file() for p in paths)
    assert "QCheckBox::indicator:checked" in css


def test_primary_button_text_is_readable_in_every_theme():
    from theme import THEME_KEYS, contrast_ratio

    for key in THEME_KEYS:
        css = build_stylesheet(0, key)
        block = re.search(r"QPushButton#Primary \{([^}]*)\}", css).group(1)
        background = re.search(r"background-color: (#[0-9a-fA-F]{6})", block).group(1)
        foreground = re.search(r"(?<!-)color: (#[0-9a-fA-F]{6})", block).group(1)
        assert contrast_ratio(foreground, background) >= 4.5, key


def test_all_selectable_themes_build_distinct_valid_stylesheets():
    from theme import TABLE_COLORS, THEME_KEYS, normalize_theme

    seen = set()
    for key in THEME_KEYS:
        css = build_stylesheet(0, key)
        assert css.count("{") == css.count("}")
        assert key in TABLE_COLORS
        seen.add(css)
    assert len(seen) == len(THEME_KEYS)
    assert normalize_theme("unknown") == "dark"
