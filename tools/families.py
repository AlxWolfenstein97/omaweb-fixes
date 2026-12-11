#!/usr/bin/env python3
"""Family recipes: one style for every site built on the same framework.

A Catppuccin style themes one site. But a framework names its colors the
same way on every site that uses it: Tailwind 4 puts its whole palette in
``--color-gray-500``, ``--color-blue-600`` and so on, on hundreds of sites.
Point those names at OmaWeb's roles once and every one of them follows the
theme, the way Qt apps follow a platform theme.

Which end of a scale is the page and which the text depends on the site:
a light site paints its page white and its text gray-900, a dark one the
other way round. OmaWeb looks at the page first and marks the root
``data-omaweb-page="light"`` or ``"dark"``; the family has a map for each.
Roles are the theme's, so the same file works in every Omarchy theme.

    python3 tools/families.py        # writes families/*.css
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]

SHADES = ["50", "100", "200", "300", "400", "500", "600", "700", "800", "900", "950"]
GRAYS = ["slate", "gray", "zinc", "neutral", "stone", "mauve", "olive", "mist", "taupe"]
# Tailwind's hues onto Catppuccin's, by name. Blue and indigo are where
# sites put their brand and links, so they take the accent, as Catppuccin's
# own styles do.
HUES = {
    "red": "red", "orange": "peach", "amber": "yellow", "yellow": "yellow",
    "lime": "green", "green": "green", "emerald": "green", "teal": "teal",
    "cyan": "sky", "sky": "sapphire", "blue": "accent", "indigo": "accent",
    "violet": "mauve", "purple": "mauve", "fuchsia": "pink", "pink": "pink",
    "rose": "maroon",
}

# Gray scale, shade by shade. A light site: white page, gray-50 panels,
# 200 borders, 500 muted text, 900 text. A dark site: the mirror image.
LIGHT_GRAYS = {
    "white": "base", "50": "mantle", "100": "surface0", "200": "surface1", "300": "surface2",
    "400": "overlay1", "500": "overlay2", "600": "subtext0", "700": "subtext1",
    "800": "text", "900": "text", "950": "text", "black": "text",
}
DARK_GRAYS = {
    "black": "crust", "950": "mantle", "900": "base", "800": "surface0", "700": "surface1",
    "600": "surface2", "500": "overlay1", "400": "overlay2", "300": "subtext0",
    "200": "subtext1", "100": "text", "50": "text", "white": "text",
}
# Colored shades near the page are tints (a pale blue notice on white, a
# deep blue one on black): the hue mixed into the page, not the full color.
LIGHT_TINTS = {"50": 12, "100": 18, "200": 28}
DARK_TINTS = {"950": 12, "900": 18, "800": 28}


def tint(role: str, share: int) -> str:
    return f"color-mix(in srgb, var(--omaweb-{role}) {share}%, var(--omaweb-base))"


def tailwind_block(page: str) -> str:
    grays = LIGHT_GRAYS if page == "light" else DARK_GRAYS
    tints = LIGHT_TINTS if page == "light" else DARK_TINTS
    out = []
    for key in ("white", "black"):
        out.append(f"--color-{key}: var(--omaweb-{grays[key]})")
    for family in GRAYS:
        for shade in SHADES:
            out.append(f"--color-{family}-{shade}: var(--omaweb-{grays[shade]})")
    for name, role in HUES.items():
        for shade in SHADES:
            value = tint(role, tints[shade]) if shade in tints else f"var(--omaweb-{role})"
            out.append(f"--color-{name}-{shade}: {value}")
    body = ";\n  ".join(v + " !important" for v in out)
    return f':root[data-omaweb-page="{page}"] {{\n  {body};\n}}\n'


def tailwind() -> str:
    detect = "^--color-(?:" + "|".join(GRAYS) + r")-(?:50|[1-9]00|950)$"
    head = (
        "/* ==OmaWebFamily==\n"
        "@name Tailwind 4\n"
        f"@detect {detect}\n"
        "@generated tools/families.py\n"
        "==/OmaWebFamily== */\n"
        "/* Tailwind 4 keeps its palette in --color-<hue>-<shade> on the root.\n"
        "   Grays go by shade onto the Catppuccin ramp, hues by name onto their\n"
        "   roles, the palest (or darkest) shades become tints of the page. */\n"
    )
    return head + tailwind_block("light") + tailwind_block("dark")


FAMILIES = {"tailwind": tailwind}


def main() -> int:
    out = ROOT / "families"
    out.mkdir(exist_ok=True)
    for name, build in FAMILIES.items():
        css = build()
        problems = check.family_problems(css)
        if problems:
            print(f"{name}: {'; '.join(problems)}", file=sys.stderr)
            return 1
        (out / f"{name}.css").write_text(css)
        print(f"families/{name}.css: {css.count('--color-')} variables")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
