# Logo options

Three marks in the app's own system: a charcoal square with the lavender offset shadow used on cards. Each has a
two-tone version and a one-colour version (`*-mono.svg`, `fill="currentColor"`) for favicons, print and dark
backgrounds. Open `preview.html` to see each one at 16, 32 and 64 px. All three were checked at 16 px in a browser.

| Option | Idea | Files |
|---|---|---|
| A. Ranked list | three bars, longest first: a list sorted by rank | `a-ranked-list.svg`, `a-ranked-list-mono.svg` |
| B. Filter gate | a funnel letting one item through: your filters run before ranking | `b-filter-gate.svg`, `b-filter-gate-mono.svg` |
| C. Step up | three rising steps: moving up | `c-step-up.svg`, `c-step-up-mono.svg` |

The current `static/logo.svg` (a bar chart) stays until the owner picks one. To switch, copy the chosen two-tone
file to `static/logo.svg` and replace the inline mark in `static/index.html`.
