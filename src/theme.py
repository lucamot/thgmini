#!/usr/bin/env python3
"""Modern-light theme layer for the thgmini GUI (the UI rehaul).

Pure styling only — no widget building here, so the GUI stays thin and
this module stays offline-testable.  `apply(root)` layers an Adwaita-ish
light look on top of the best ttk theme available: ttkthemes' ``arc``
(the closest Adwaita look in the set) when the optional ttkthemes
dependency is installed, otherwise the built-in ``clam`` with the same
style tokens on top.

The style tokens registered here are what the reworked layout uses:
header bar, muted captions, card frames, the tabbed inspector, tool
mode buttons (armed = accent) and the results table.
"""
import sys

# ---- Adwaita-ish light palette ------------------------------------------
BG         = '#f6f5f4'   # window background
CARD       = '#ffffff'   # panels, table body, entries
HEADER     = '#ececec'   # header bar / notebook tabs (unselected)
BORDER     = '#d6d3d1'
TEXT       = '#241f31'
MUTED      = '#77767b'
ACCENT     = '#3584e4'   # interactive accent (armed tool mode, focus)
ACCENT_TXT = '#ffffff'
SEL_BG     = '#d5e5f8'   # table row selection

# theme preference order; first available wins ('arc' ~ Adwaita)
THEME_PREFERENCE = ('arc', 'adapta', 'yaru', 'clam')


def ui_font(size=11, weight=None, family=None):
    """System UI font tuple for ttk styles; family=None auto-detects."""
    if family is None:
        family = 'Helvetica Neue' if sys.platform == 'darwin' else 'DejaVu Sans'
    f = [family, size]
    if weight:
        f.append(weight)
    return tuple(f)


def apply(root):
    """Apply the modern-light theme to `root`; returns the theme name used."""
    from tkinter import ttk
    try:
        from ttkthemes import ThemedStyle
        style = ThemedStyle(root)
        avail = list(getattr(style, 'themes', ()) or ())
        theme = 'clam'
        for name in THEME_PREFERENCE:
            if name in avail:
                style.set_theme(name)
                theme = name
                break
        else:
            style.theme_use('clam')
    except ImportError:
        style = ttk.Style(root)
        style.theme_use('clam')
        theme = 'clam'

    root.configure(bg=BG)
    base = ui_font(11)

    style.configure('.', font=base, foreground=TEXT)
    # -- header bar
    style.configure('Header.TFrame', background=HEADER, borderwidth=0,
                    relief='flat')
    style.configure('Header.TLabel', background=HEADER, foreground=TEXT)
    style.configure('HeaderMuted.TLabel', background=HEADER, foreground=MUTED)
    # -- captions / panels
    style.configure('Muted.TLabel', background=BG, foreground=MUTED)
    style.configure('Card.TFrame', background=CARD)
    style.configure('Card.TLabelframe', background=CARD, borderwidth=1)
    style.configure('Card.TLabelframe.Label', background=BG, foreground=MUTED)
    # -- buttons: plain + tool mode (armed tool = accent filled)
    style.configure('TButton', padding=(10, 5))
    # Tool-mode buttons share one layout built from the arc 'Toolbutton'
    # elements: on image-based themes (arc) the armed look comes from the
    # widget's 'selected' state image, on flat ones (clam) from the
    # background option below — same result on both.
    tool_layout = [('Toolbutton.focus', {'sticky': 'nswe', 'children': [
        ('Toolbutton.padding', {'sticky': 'nswe', 'children': [
            ('Toolbutton.label', {'expand': '1', 'sticky': 'nswe'})]})]})]
    style.configure('Tool.TButton', padding=(8, 5), background=CARD,
                    foreground=TEXT)
    style.configure('ToolOn.TButton', padding=(8, 5), background=ACCENT,
                    foreground=ACCENT_TXT)
    for s in ('Tool.TButton', 'ToolOn.TButton'):
        style.layout(s, tool_layout)
    style.map('Tool.TButton',
              background=[('active', SEL_BG)],
              foreground=[('active', TEXT)])
    style.map('ToolOn.TButton',
              background=[('active', '#4a93e8')],
              foreground=[('active', ACCENT_TXT)])
    # -- results table
    style.configure('Treeview', background=CARD, fieldbackground=CARD,
                    borderwidth=0, rowheight=24)
    style.configure('Treeview.Heading', background=HEADER, foreground=TEXT,
                    padding=(8, 5), relief='flat')
    style.map('Treeview', background=[('selected', SEL_BG)],
              foreground=[('selected', TEXT)])
    # -- tabbed inspector
    style.configure('TNotebook', background=BG, borderwidth=0)
    style.configure('TNotebook.Tab', background=HEADER, foreground=TEXT,
                    padding=(14, 7), borderwidth=0)
    style.map('TNotebook.Tab',
              background=[('selected', CARD)],
              foreground=[('selected', TEXT)],
              expand=[('selected', (0, 2, 0, 0))])
    # -- misc controls
    style.configure('TCheckbutton', padding=(2, 4))
    style.configure('TRadiobutton', padding=(2, 4))
    return theme