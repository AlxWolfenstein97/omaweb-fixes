# OmaWeb fixes

**Small per-site fixes for [OmaWeb](https://github.com/AlxWolfenstein97/omaweb),
the Omarchy plugin that paints websites in your theme's colors. When a site's
redesign slips past the Catppuccin styles, or a page needs a nudge under Dark
Reader's engine, the fix lands here. OmaWeb picks new fixes up on its own, at
most once a week after `omarchy update`, or right away with
`omaweb engine fetch`.**

Fixes are data, not code: plain CSS that only recolors. They're kept apart
from the plugin so a new fix never means a new plugin release.

## What's in here

OmaWeb paints a page one of three ways: a Catppuccin style (written by hand
for that site), the remap (the site's own color variables pointed at your
theme), or Dark Reader's engine (everything else). Each way gets a few
things wrong somewhere, and a fix is the small patch for one of them. Every
fix colors with your theme's roles (base, text, accent and the rest), never
fixed colors, so one fix works in every theme, light or dark.

- **Gaps in a Catppuccin style.** A site redesigns and the style misses a
  part: YouTube's new color names, Gmail's new white panels, Bing's search
  box on its newer home page.
  The fix covers that part until Catppuccin catches up.
- **Nudges for Dark Reader's engine.** It guesses colors without knowing
  the site: Google's Material buttons, Microsoft's sliders, QR codes it
  would turn dark (they stay black on white so your phone can read them).
- **Which engine a site gets.** Some fixes are only a header: a page a
  style claims but wasn't written for goes to Dark Reader's engine (Quizlet's
  front page, Outlook), a site the remap does better gets the remap (your
  router's LuCI), a site that ships its own themes is left as it is
  (omarchy.org).
- **Cookie banners** from the common vendors (OneTrust, Cookiebot and the
  like) and Microsoft's own, which paint white panels over a themed page.
- **Google Docs**, whose page is drawn on a canvas no stylesheet reaches:
  its fix turns on OmaWeb's canvas recoloring.

**Why some fixes are rebuilt every day:** a few sites name their colors
with scrambled codes (`--t3e41d7b17b187f69`) that change with every new
build, faster than any hand-written style can follow. Those fixes aren't
written by hand: a daily job downloads the site's live stylesheet, places
each color on your theme's roles by Catppuccin's rules (grays by where they
sit between the page and its text, colors by hue), and commits only when
the site changed. A reshuffle on their side is followed within a day. The
sites are the recipes in `sites/`; one whose stylesheet only shows up in a
real browser is marked `"manual"` and rebuilt by hand, and so is one that refuses scripts
(TabNews).

<details>
<summary><strong>How it works</strong> (writing a fix, the checks, the test runs)</summary>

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
  Catppuccin style or the remap paints), `remap` (remapped pages only),
  `reader` (pages under Dark Reader's engine) or `any`.
- **The engine choice** for the matched pages, as header lines:
  **`@remap on`** picks them for the remap (only where the audit measured it
  better), **`@remap off`** keeps the remap off them; **`@styles off`** keeps
  the Catppuccin styles off a page a style claims but wasn't written for
  (such a fix can be a header and nothing else); **`@reader on`** hands
  them to Dark Reader's engine while it's on, for a site whose style paints
  only part of it (Gmail's leaves an opened mail white); **`@reader off`**
  keeps Dark Reader's engine and the remap off, for a site that ships its
  own themes and draws them as meant (omarchy.org); **`@canvas on`**
  recolors what the page draws on 2D canvases (Google Docs).
- **Colors are roles, never values.** `var(--omaweb-base)`,
  `var(--omaweb-surface0)`, `var(--omaweb-text)`, `var(--omaweb-accent)` and
  the rest of Catppuccin's 26 names. An Omarchy theme names fewer colors
  (background, text, accent and its 16 terminal colors): OmaWeb maps those
  across and blends the rest from them. `accent` is the theme's accent (Catppuccin's `mauve` slot
  in OmaWeb). **`--omaweb-light-*`** and **`--omaweb-dark-*`** are the theme
  in its own mode and a twin OmaWeb makes from it in the other, for a site
  the user set to the opposite mode; give the plain role as the fallback:
  `var(--omaweb-light-base, var(--omaweb-base))`.
- **An icon that's a picture** can't take a color, only a filter. Every role
  also comes as a filter that paints an icon in that color, the way
  Catppuccin's styles do it: `filter: var(--omaweb-crust-filter, none)`.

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
  as Catppuccin's styles put links, then pink), keeping transparency. A
  colored panel close to the site's background (light blue on white) is a
  tint, not a color: it becomes a little of the role mixed into the theme's
  background, so it stays a quiet panel in a dark theme;
- a recipe can pin roles by hand (`"pins"`: TabNews's header is always
  `mantle`), so the parts that matter look designed while the rest follows
  the site;
- a daily job reruns it and commits only when the site changed, so a
  reshuffle on the site's side is followed within a day;
- a recipe marked `"manual"` names its stylesheets as read in a real
  browser, for sites that serve scripts a different build (ChatGPT) or refuse them
  (TabNews). The
  daily job skips it; `python3 tools/regenerate.py chatgpt` rebuilds it, and
  the audit notices when it drifts.

## Checking the whole set

`tools/audit.mjs` checks how well every Catppuccin style themes its site, in
whatever Omarchy theme is active. It opens each site's public front page in a
throwaway headless Chromium (no cookies, no accounts), adds OmaWeb's compiled
style the way the extension does, and looks at what's on screen:

- **palette:** how much of the screen is in the theme's colors, sampled on a
  grid the way your eye sees it (pictures and videos don't count, and
  neither do dialog backdrops);
- **bright:** how much is a bright surface on a dark theme;
- **text:** how much visible text is in the theme's colors.

Each site comes out `themed`, `partial` or `broken`, or `blocked` when the
site answers with a bot check (left alone, never worked around). Sites are
visited one at a time, a few seconds apart, once per run.

Every run writes `reports/<date>/report.json`, kept in the repository: the
history of what broke and when. Screenshots stay on the machine that ran it.

```bash
node tools/audit.mjs                 # every style (about 20 minutes)
node tools/audit.mjs youtube github  # some
AUDIT_NO_FIXES=1 node tools/audit.mjs youtube   # without this repo's fixes
```

`audit/pages.json` points a style at a better page to check when the front
page isn't what the style is for (GitHub's logged-out landing page, say).

`tools/compare.py` makes a sheet of screenshots per site: the site in its own
light and dark colors, then the Catppuccin style, Dark Reader's engine and
the remap, each with and without this repo's fixes, and what OmaWeb does with
the user's settings. It's the reference for a fix: what the site looked like,
and what each engine made of it.

```bash
python3 tools/compare.py bing.com    # one site
python3 tools/compare.py --fixed     # every site a fix names (about an hour)
```

`tools/final-run.sh` is the full run before a release: every style's page,
every site a fix names and the lists in `runs/` (the survey of popular sites,
Linux distributions and Windows mods, and `mine.txt` when it's there), each in
every view, under the active theme and again under Catppuccin Latte, with
shots further down each page. It builds the Latte copy itself and starts
Syncthing and the InvokeAI test copy for their local pages. About ten hours.
`runs/blocked.txt` lists the survey sites a headless browser can't reach
(bot checks, logins, regions); those get checked by hand.
Once a month, on Patch Tuesday, a GitHub job runs `tools/survey_diff.py`:
it compares today's top 1000 popular sites (Tranco) with the list the survey
came from (`runs/tranco.txt`). New sites that have a front page, each with a
quick note on how it keeps its colors, and tracked sites that dropped out
fail the run, so GitHub mails it. Nothing gets added by itself: pick what to
track in `runs/`, then `python3 tools/survey_diff.py --update` and commit.
`tools/manual-views.sh <tag>` does that half in a Chrome profile of its
own, apart from your everyday one and never synced: each site
in `runs/manual.txt` (logins, bot checks, your router; `--vpn` for the
region-locked ones), shot in every view by switching OmaWeb's engines, plus
one shot further down in what OmaWeb does (the run's other views are only
references), one sheet per site in `reports/manual/<tag>/`. Run
`tools/manual-views.sh setup` first to log in and click through any bot check,
then the script once per theme, with the browser in front. On a new box, run
`tools/local-apps.sh` once first: it installs Syncthing and a test copy of
InvokeAI (CPU only, no models, about 3 GB) for those local pages.

The lists in `runs/` are plain text, one site per line, and nothing but the
run reads them: OmaWeb itself takes only `fixes/*.css` from this repository,
so adding a site there changes nothing for anyone's browser. Names on the
lists are as the sites give them. Windows mods are there because people
look at them; a list naming one isn't an endorsement.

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

## How fixes are chosen

Fixes stay small. When a site looks wrong, look for the cause in this order,
and stop at the first that fits:

1. **The engine.** A bug or gap in OmaWeb or its Dark Reader patch fixes every
   site at once (Dark Reader skipping `light-dark()` with hex colors, a style
   for a browser add-on holding Dark Reader back). Those go to OmaWeb itself.
2. **A pattern.** One fix for a shared tool covers every site using it: a
   consent banner vendor, Google's Material buttons, QR codes kept black on
   white so a phone can read them.
3. **The engine choice for a site.** A header line, no CSS: `@engine reader`
   with `@styles off`, `@reader on` or `@reader off`, `@remap on` or `@remap off`.
4. **A few selectors** for one thing that's actually wrong, in the theme's
   roles. Never a hand-written theme for a whole site: that's Catppuccin's
   work, in [catppuccin/userstyles](https://github.com/catppuccin/userstyles).

Pick colors from a reference, not from numbers alone:
`python3 tools/compare.py <site>` shows the site in its own light and dark
colors next to every engine. Map what the site means onto the roles: its
raised surfaces onto surface0/1, an "on" control onto the accent, a
destructive button onto red, a main button onto the accent with base text.
Check the result the same way before pushing.

## Adding a fix

Hand-written fixes go in `fixes/<site>.css`. Generated ones get a recipe in
`sites/<site>.json` and come from `python3 tools/regenerate.py <site>`. Check
with `python3 tools/check.py` before pushing. Issues and pull requests are
welcome, including fixes that belong upstream in
[catppuccin/userstyles](https://github.com/catppuccin/userstyles): they can
live here until upstream has them.

</details>

## License

MIT. The fixes recolor other people's sites and carry none of their code.
