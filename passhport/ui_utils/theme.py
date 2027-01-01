# -*-coding:Utf-8 -*-
"""Colors of the menu, chosen by the user in passhweb. Only the menu: nothing
else may ever have colors, scripts read it"""

# Title, number, name of a target: colors readable on black and on white.
# The rest keeps the color of the terminal
COLORS = {"dark": (67, 244, 67), "nord": (67, 109, 67),
          "gruvbox": (166, 136, 100), "catppuccin-latte": (97, 74, 133),
          "catppuccin": (133, 74, 97), "diamond": (38, 244, 38),
          "phosphor": (34, 28, 34)}


def painter(theme, environ):
    """Return a function (title, number or name; text) -> colored text"""
    colors = COLORS.get(theme)
    if not colors or environ.get("NO_COLOR") or \
       "256color" not in environ.get("TERM", ""):
        return lambda kind, text: text
    colors = dict(zip(("title", "number", "name"), colors))
    return lambda kind, text: "\033[%s38;5;%dm%s\033[0m" % (
        "1;" if kind != "number" else "", colors[kind], text)
