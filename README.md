# OmaWeb fixes

**Small per-site fixes for [OmaWeb](https://github.com/AlxWolfenstein97/omaweb),
the Omarchy plugin that paints websites in your theme's colors. When a site's
redesign slips past the Catppuccin styles, or a page needs a nudge under Dark
Reader's engine, the fix lands here. OmaWeb picks new fixes up on its own, at
most once a week after `omarchy update`, or right away with
`omaweb engine fetch`.**

Fixes are data, not code: plain CSS that only recolors. They're kept apart
from the plugin so a new fix never means a new plugin release.

## How a fix looks

```css
/* ==OmaWebFix==
@name YouTube
@match domain youtube.com
@engine styles
==/OmaWebFix== */
html[dark] {
  --t3e41d7b17b187f69: var(--omaweb-base) !important;
}
```

- **`@match`** works like Stylus and the Catppuccin styles: `domain`,
  `prefix`, `url` or `regexp`, one per line, as many as needed.
- **`@engine`** says which pages the fix belongs to: `styles` (pages a
  Catppuccin style paints), `reader` (pages under Dark Reader's engine) or
  `any`.
- **Colors are roles, never values.** `var(--omaweb-base)`,
  `var(--omaweb-surface0)`, `var(--omaweb-text)`, `var(--omaweb-accent)` and
  the rest of Catppuccin's 26 names. OmaWeb fills them in from the current
  Omarchy theme, so one fix works in every theme, light or dark. `accent` is
  the theme's accent (Catppuccin's `mauve` slot in OmaWeb).

## Generated fixes

Some sites keep their whole palette in their own CSS variables, set straight
to colors. YouTube moved to about 120 scrambled names like
`--t3e41d7b17b187f69`, which the Catppuccin style doesn't reach. Those fixes
are generated instead of hand-written:

- a recipe in `sites/` says where the site's stylesheet is, which variables
  to read and what the site's own background and text are;
- `tools/regenerate.py` fetches the stylesheet and `tools/remap.py` maps
  every color onto a role: grays by where they sit between the site's
  background and text (base, surfaces, overlays, subtexts, text), colors by
  hue (red, peach, yellow, green, teal, then blues and purples on the accent,
  as Catppuccin's styles put links, then pink), keeping transparency;
- a daily job reruns it and commits only when the site changed, so a
  reshuffle on the site's side is followed within a day.

## The baseline every fix passes

`tools/check.py` runs on every push, and OmaWeb runs the same checks again
before it uses a fix, so a bad fix is refused on both ends:

- a header with `@name`, at least one `@match` and a known `@engine`;
- nothing that loads anything: no `url()`, `image-set()`, `@import` or
  `@font-face`, so a fix can't fetch a file or tell anyone which pages you
  visit;
- nothing that runs code: no `expression()`, `behavior`, `-moz-binding` or
  `javascript:`;
- no backslash escapes, which could hide any of the above;
- at most 256 KiB.

## Adding a fix

Hand-written fixes go in `fixes/<site>.css`. Generated ones get a recipe in
`sites/<site>.json` and come from `python3 tools/regenerate.py <site>`. Check
with `python3 tools/check.py` before pushing. Issues and pull requests are
welcome, including fixes that belong upstream in
[catppuccin/userstyles](https://github.com/catppuccin/userstyles): they can
live here until upstream has them.

## License

MIT. The fixes recolor other people's sites and carry none of their code.
