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
        for sel in (
            "QMenu {",
            "QToolTip {",
            "QScrollBar:horizontal",
            "QSpinBox::up-button",
            "QDateEdit::drop-down",
            "QTimeEdit::up-button",
            "QTimeEdit::down-button",
            "QFrame#Separator",
            "QRadioButton::indicator {",
            "QRadioButton::indicator:hover",
            "QRadioButton::indicator:checked {",
            "QRadioButton::indicator:disabled",
        ):
            assert sel in css
        assert css.count("{") == css.count("}")


def test_checkbox_tick_and_arrows_reference_existing_icon_files():
    from pathlib import Path

    css = build_stylesheet(0, "dark")
    paths = re.findall(r'image: url\("([^"]+)"\)', css)
    assert paths, "icons could not be written; checkbox would have no tick"
    assert all(Path(p).is_file() for p in paths)
    assert "QCheckBox::indicator:checked" in css
    # The checked radio needs its inner-dot image too, or the selected
    # option reads as an empty circle on dark themes.
    assert re.search(r"QRadioButton::indicator:checked \{ image: url\(", css)


def test_radio_indicator_is_round_and_checked_state_is_filled():
    from theme import THEME_KEYS

    for key in THEME_KEYS:
        css = build_stylesheet(0, key)
        base = re.search(r"QRadioButton::indicator \{([^}]*)\}", css).group(1)
        assert "border-radius: 9px" in base, key  # round, unlike the 5px checkbox
        checked = re.search(r"QRadioButton::indicator:checked \{([^}]*)\}", css).group(1)
        base_bg = re.search(r"background-color: (#[0-9a-fA-F]{6})", base).group(1)
        checked_bg = re.search(r"background-color: (#[0-9a-fA-F]{6})", checked).group(1)
        assert checked_bg != base_bg, key  # selected option must visibly fill


def test_primary_button_text_is_readable_in_every_theme():
    from theme import THEME_KEYS, contrast_ratio

    for key in THEME_KEYS:
        css = build_stylesheet(0, key)
        block = re.search(r"QPushButton#Primary \{([^}]*)\}", css).group(1)
        background = re.search(r"background-color: (#[0-9a-fA-F]{6})", block).group(1)
        foreground = re.search(r"(?<!-)color: (#[0-9a-fA-F]{6})", block).group(1)
        assert contrast_ratio(foreground, background) >= 4.5, key


def test_every_theme_passes_text_contrast():
    """Regression guard for the original-theme contrast audit.

    Every theme must keep body, dimmed, section and empty-state text at
    WCAG 4.5:1 against the window background, and the primary-button label
    readable on the accent in its normal, hover and pressed states (the
    hover/pressed states used to go unreadable when on_accent was dark).
    """
    from theme import THEME_KEYS, contrast_ratio

    def grab(css, pattern):
        return re.search(pattern, css).group(1)

    for key in THEME_KEYS:
        css = build_stylesheet(0, key)
        bg = grab(css, r"QMainWindow, QWidget#Root, QDialog \{\s*background-color: (#[0-9a-fA-F]{6})")
        fg = grab(css, r"QMainWindow, QWidget#Root, QDialog \{[^}]*?(?<!-)color: (#[0-9a-fA-F]{6})")
        dim = grab(css, r"QLabel#Subtitle \{[^}]*?color: (#[0-9a-fA-F]{6})")
        sec = grab(css, r"QLabel#SectionTitle \{[^}]*?color: (#[0-9a-fA-F]{6})")
        empty = grab(css, r"QLabel#EmptyState \{[^}]*?color: (#[0-9a-fA-F]{6})")
        assert contrast_ratio(fg, bg) >= 4.5, (key, "fg/bg")
        assert contrast_ratio(dim, bg) >= 4.5, (key, "dim/bg")
        assert contrast_ratio(sec, bg) >= 4.5, (key, "sec_fg/bg")
        # Empty-state/disabled text is guarded for all 17 themes (the two
        # new light themes had the same weakness and were fixed with it).
        assert contrast_ratio(empty, bg) >= 4.5, (key, "empty/bg")
        prim = re.search(r"QPushButton#Primary \{([^}]*)\}", css).group(1)
        prim_bg = re.search(r"background-color: (#[0-9a-fA-F]{6})", prim).group(1)
        prim_fg = re.search(r"(?<!-)color: (#[0-9a-fA-F]{6})", prim).group(1)
        assert contrast_ratio(prim_fg, prim_bg) >= 4.5, (key, "on_accent/accent")
        for state in ("hover", "pressed"):
            state_bg = grab(css, rf"QPushButton#Primary:{state} \{{[^}}]*?background-color: (#[0-9a-fA-F]{{6}})")
            assert contrast_ratio(prim_fg, state_bg) >= 4.5, (key, f"on_accent/accent_{state}")


def test_status_badges_and_table_colors_are_readable():
    from theme import TABLE_COLORS, THEME_KEYS, contrast_ratio

    for table in (STATUS_STYLES, STATUS_STYLES_LIGHT):
        for status, (_label, fg, bg) in table.items():
            assert contrast_ratio(fg, bg) >= 4.5, (status, fg, bg)
    for key in THEME_KEYS:
        colors = TABLE_COLORS[key]
        assert contrast_ratio(colors["text"], colors["track"]) >= 4.5, key


def test_selected_queue_row_text_is_readable_in_every_theme():
    """Selected queue rows must stay readable: the selection tint is pale on
    light themes, so their text is the dark title colour, not white on-accent.
    """
    from theme import THEME_KEYS, contrast_ratio

    def blend(rgba, base):
        r, g, b, a = (float(v) for v in rgba)
        base = base.lstrip("#")
        br, bg, bb = (int(base[i : i + 2], 16) for i in (0, 2, 4))
        out = tuple(round(c * a + bc * (1 - a)) for c, bc in ((r, br), (g, bg), (b, bb)))
        return f"#{out[0]:02x}{out[1]:02x}{out[2]:02x}"

    for key in THEME_KEYS:
        css = build_stylesheet(0, key)
        queue = re.search(r"QTreeWidget#Queue \{([^}]*)\}", css).group(1)
        bases = [
            re.search(r"background-color: (#[0-9a-fA-F]{6})", queue).group(1),
            re.search(r"alternate-background-color: (#[0-9a-fA-F]{6})", queue).group(1),
        ]
        rule = re.search(r"QTreeWidget#Queue::item:selected \{([^}]*)\}", css).group(1)
        rgba = re.search(r"background-color: rgba\((\d+), (\d+), (\d+), (\d+)\)", rule)
        sel_fg = re.search(r"(?<!-)color: (#[0-9a-fA-F]{6})", rule).group(1)
        for base in bases:
            sel_bg = blend((*rgba.groups()[:3], int(rgba.group(4)) / 255), base)
            assert contrast_ratio(sel_fg, sel_bg) >= 4.5, (key, sel_fg, sel_bg, base)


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
