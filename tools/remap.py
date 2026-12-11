#!/usr/bin/env python3
"""Remap a site's own color variables onto Catppuccin roles.

Many sites keep their palette in CSS custom properties set to fixed colors
(YouTube: about 120 scrambled ``--t<hex>`` names). A userstyle that themes
older variable names misses them. This reads the site's stylesheet, takes
every matching variable's dark and light value, and writes a fix that points
each one at an OmaWeb role variable (``var(--omaweb-surface0)`` and so on), so
one fix works in every Omarchy theme, light or dark.

How a color picks its role, the Catppuccin way:

* grays go by where they sit between the site's own background and text:
  0 is the background (``base``), 1 the text (``text``), and the Catppuccin
  ramp in between (surface0..2, overlay0..2, subtext0..1; mantle and crust
  just below the background);
* colors go by hue: red, peach, yellow, green, teal, then blues and purples
  on the accent (links, as Catppuccin's styles put them), then pink;
* transparency is kept: ``rgb(from var(--omaweb-text) r g b / 0.1)``.

No network here: ``regenerate.py`` fetches, this only maps.
"""

from __future__ import annotations

import colorsys
import re
from typing import Iterator

RAMP = [
    ("crust", -0.06), ("mantle", -0.03), ("base", 0.0),
    ("surface0", 0.10), ("surface1", 0.17), ("surface2", 0.25),
    ("overlay0", 0.35), ("overlay1", 0.45), ("overlay2", 0.55),
    ("subtext0", 0.68), ("subtext1", 0.80), ("text", 1.0),
]

_HEX = re.compile(r"^#([0-9a-f]{3,8})$")
_RGB = re.compile(r"^rgba?\(([^)]+)\)$")


def parse_color(value: str) -> tuple[float, float, float, float] | None:
    """(r, g, b, a) with r, g, b in 0..255, or None for anything else."""
    v = value.strip().lower()
    m = _HEX.match(v)
    if m:
        h = m.group(1)
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h)
        if len(h) not in (6, 8):
            return None
        r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
        a = int(h[6:8], 16) / 255 if len(h) == 8 else 1.0
        return r, g, b, a
    m = _RGB.match(v)
    if m:
        parts = [p for p in re.split(r"[\s,/]+", m.group(1)) if p]
        try:
            nums = [float(p.rstrip("%")) for p in parts]
        except ValueError:
            return None
        if len(nums) < 3:
            return None
        a = nums[3] if len(nums) > 3 else 1.0
        if len(parts) > 3 and parts[3].endswith("%"):
            a /= 100
        return nums[0], nums[1], nums[2], a
    return None


def _hls(r: float, g: float, b: float) -> tuple[float, float, float]:
    """(hue in degrees, saturation, lightness), as CSS HSL."""
    h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
    return h * 360, s, l


def hue_role(h: float) -> str:
    if h < 15 or h >= 345:
        return "red"
    if h < 40:
        return "peach"
    if h < 70:
        return "yellow"
    if h < 165:
        return "green"
    if h < 195:
        return "teal"
    if h < 320:
        return "accent"
    return "pink"


def _position(l: float, bg_l: float, fg_l: float) -> float:
    """Where a lightness sits between the site's background (0) and text (1)."""
    return (l - bg_l) / (fg_l - bg_l) if fg_l != bg_l else 0.0


def role_for(color: tuple[float, float, float, float], bg_l: float, fg_l: float) -> str:
    r, g, b, _a = color
    h, s, l = _hls(r, g, b)
    if s < 0.2 or l < 0.06 or l > 0.97:
        return min(RAMP, key=lambda item: abs(item[1] - _position(l, bg_l, fg_l)))[0]
    return hue_role(h)


def tint_share(color: tuple[float, float, float, float], bg_l: float, fg_l: float) -> int | None:
    """A colored surface close to the site's background (light blue on white,
    deep blue on black) is a tint, not a color: the share of the role to mix
    into the background, or None for a real color."""
    r, g, b, _a = color
    h, s, l = _hls(r, g, b)
    if s < 0.2 or l < 0.06 or l > 0.97:
        return None
    t = _position(l, bg_l, fg_l)
    if t >= 0.3:
        return None
    return 12 if t < 0.12 else 22


def lightness(value: str) -> float:
    color = parse_color(value)
    if not color:
        raise ValueError(f"not a color: {value}")
    return _hls(*color[:3])[2]


def remap_value(value: str, bg: str, fg: str, role: str | None = None) -> str | None:
    color = parse_color(value)
    if not color:
        return None
    bg_l, fg_l = lightness(bg), lightness(fg)
    alpha = color[3]
    tint = None if role else tint_share(color, bg_l, fg_l)
    role = role or role_for(color, bg_l, fg_l)
    if tint:
        mixed = f"color-mix(in srgb, var(--omaweb-{role}) {tint}%, var(--omaweb-base))"
        return mixed if alpha >= 1 else f"rgb(from {mixed} r g b / {round(alpha, 3):g})"
    if alpha >= 1:
        return f"var(--omaweb-{role})"
    return f"rgb(from var(--omaweb-{role}) r g b / {round(alpha, 3):g})"


# --------------------------------------------------------------------------- css reading

def _strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def rules(css: str) -> Iterator[tuple[str, str]]:
    """Top-level ``selector { declarations }`` pairs; at-rule blocks skipped."""
    css = _strip_comments(css)
    i, n = 0, len(css)
    while i < n:
        brace = css.find("{", i)
        if brace < 0:
            return
        selector = css[i:brace].strip()
        depth, j = 1, brace + 1
        while j < n and depth:
            c = css[j]
            if c in "\"'":
                end = css.find(c, j + 1)
                j = n if end < 0 else end
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
            j += 1
        body = css[brace + 1:j - 1]
        semi = selector.rfind(";")
        if semi >= 0:  # stray @charset/@import before the rule
            selector = selector[semi + 1:].strip()
        if not selector.startswith("@"):
            yield selector, body
        elif selector.startswith("@layer"):
            # Cascade layers hold ordinary rules (StyleX puts everything in one).
            yield from rules(body)
        i = j


def declarations(body: str) -> Iterator[tuple[str, str]]:
    for part in body.split(";"):
        name, sep, value = part.partition(":")
        if sep:
            yield name.strip(), value.strip()


def collect(css: str, pattern: str, modes: dict[str, list[str]]) -> dict[str, dict[str, str]]:
    """{variable: {mode: value}} for variables matching ``pattern``, where a
    rule belongs to a mode when one of its selectors is in ``modes[mode]``."""
    want = re.compile(pattern)
    out: dict[str, dict[str, str]] = {}
    for selector, body in rules(css):
        parts = {s.strip() for s in selector.split(",")}
        for mode, selectors in modes.items():
            if parts & set(selectors):
                for name, value in declarations(body):
                    if want.match(name):
                        out.setdefault(name, {})[mode] = value
    return out


_LIGHTDARK = re.compile(
    r"^var\(--lightningcss-light,\s*([^()]+(?:\([^()]*\))?)\)\s*var\(--lightningcss-dark,\s*([^()]+(?:\([^()]*\))?)\)$")


def remap_lightdark(value: str, recipe: dict, role: str | None = None) -> str | None:
    """Lightning CSS's light-dark() fallback, ``var(--lightningcss-light, A)
    var(--lightningcss-dark, B)``: map each half with its own mode's
    background and text, and keep the switch."""
    m = _LIGHTDARK.match(value.strip())
    if not m:
        return None
    light, dark = recipe["lightdark"]["light"], recipe["lightdark"]["dark"]
    a = remap_value(m.group(1), light["background"], light["text"], role)
    b = remap_value(m.group(2), dark["background"], dark["text"], role)
    if not a or not b:
        return None
    return f"var(--lightningcss-light, {a}) var(--lightningcss-dark, {b})"


def build(css: str, recipe: dict) -> tuple[str, dict[str, int]]:
    """The fix's CSS body for one recipe, and how many variables each mode got."""
    modes = {name: spec["from"] for name, spec in recipe["modes"].items()}
    found = collect(css, recipe["variables"], modes)
    blocks, counts = [], {}
    for name, spec in recipe["modes"].items():
        if "selector" not in spec:  # read-only, a fallback for the others
            continue
        lines = []
        for var in sorted(found):
            value = found[var].get(name) or (found[var].get(spec["fallback"]) if spec.get("fallback") else None)
            if not value:
                continue
            # Hand-picked roles from the recipe win over the rules.
            pinned = next((r for pat, r in (recipe.get("pins") or {}).items() if re.search(pat, var)), None)
            if recipe.get("lightdark") and value.lstrip().startswith("var(--lightningcss-light"):
                mapped = remap_lightdark(value, recipe, pinned)
            else:
                mapped = remap_value(value, spec["background"], spec["text"], pinned)
            # "roles": paint this mode from --omaweb-<mode>-*, the theme in
            # its own mode or OmaWeb's made-up twin in the other (1.5.7+).
            if mapped and spec.get("roles") in ("light", "dark"):
                # With the plain role behind it, for OmaWeb before 1.5.7.
                mapped = re.sub(r"var\(--omaweb-([a-z0-9]+)\)",
                                lambda m: f"var(--omaweb-{spec['roles']}-{m[1]}, var(--omaweb-{m[1]}))", mapped)
            if mapped:
                lines.append(f"  {var}: {mapped} !important;")
        counts[name] = len(lines)
        if lines:
            block = f"{spec['selector']} {{\n" + "\n".join(lines) + "\n}\n"
            # "scheme": the mode's mapping goes where the theme is light or
            # dark, whatever the site's own switch says. Omarchy keeps the
            # browser's color scheme paired with the theme's, so a site set
            # to light on a dark theme still gets the dark theme's mapping.
            if spec.get("scheme") in ("light", "dark"):
                block = f"@media (prefers-color-scheme: {spec['scheme']}) {{\n{block}}}\n"
            blocks.append(block)
    return "\n".join(blocks), counts
