#!/usr/bin/env python3
"""Tests for the UI-rehaul theme layer (src/theme.py).

Run:  python3 tests/test_theme.py
Covers: the pure palette/font helpers (no display) and apply(root) on a
real Tk root when a display is available (skipped otherwise): theme
selection order, style-token registration (header bar, tool buttons,
table), and the no-ttkthemes fallback.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                '..', 'src'))
import theme  # noqa: E402


def test_palette():
    for c in (theme.BG, theme.CARD, theme.HEADER, theme.TEXT, theme.MUTED,
              theme.ACCENT, theme.ACCENT_TXT, theme.SEL_BG):
        assert isinstance(c, str) and c.startswith('#') and len(c) == 7, c
    assert theme.THEME_PREFERENCE[0] == 'arc'
    assert 'clam' in theme.THEME_PREFERENCE          # always-available last


def test_ui_font():
    f = theme.ui_font(12, 'bold')
    assert isinstance(f, tuple) and f[1] == 12 and f[-1] == 'bold'
    assert len(theme.ui_font()) == 2
    assert theme.ui_font(11, family='X')[0] == 'X'


def test_apply_with_display():
    import tkinter as tk
    from tkinter import ttk
    try:
        root = tk.Tk()
    except tk.TclError:
        print('  (no display — apply() test skipped)')
        return
    try:
        used = theme.apply(root)
        assert used in theme.THEME_PREFERENCE, used
        style = ttk.Style(root)
        assert style.lookup('Header.TFrame', 'background') == theme.HEADER
        assert style.lookup('ToolOn.TButton', 'background') == theme.ACCENT
        assert str(style.lookup('Treeview', 'rowheight')) == '24'
        assert root['bg'] == theme.BG
        # the app builds on top of the theme without breaking
        import thgmini
        app = thgmini.App(root)
        assert app.theme in theme.THEME_PREFERENCE
    finally:
        root.destroy()


def main():
    test_palette()
    test_ui_font()
    test_apply_with_display()
    print('ALL THEME TESTS PASS')


if __name__ == '__main__':
    main()