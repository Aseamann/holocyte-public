# Pages people can find

On the public site every cell has a page of its own that search engines can read and that looks right when shared.
None of it is written in the viewer. It comes from one text file and one picture per cell, plus what the project
already has: the built scene, the guided tour and the data page.

| Address | What it is | Made from |
|---|---|---|
| `/` | The viewer, with a description of Holocyte and links to every cell | `HOME` in `scripts/build_pages.py` |
| `/cell/<name>` | The viewer with that cell open. "About this cell" holds the text | `config/pages/<cell>.toml`, the scene, the tour |
| `/cells/` | Every cell with its picture | the same files |
| `/evidence/<cell>.html` | Real data beside the model | `config/evidence/<cell>.toml`, see [EVIDENCE.md](EVIDENCE.md) |
| `/sitemap.xml` | All of the above, with the day each last changed (from git) and its pictures | `scripts/build_pages.py` |

`scripts/build_site.sh` runs `scripts/build_pages.py`, which writes `pages.json` for `deploy/site/gate.py`, and then
`scripts/check_site.py`, which starts the real gate on the package and walks every page and link.

## For a new cell

1. Copy the closest file in `config/pages/`.

   | Field | Meaning |
   |---|---|
   | `slug` | The address. Never change it once the cell is public, because links to it would break |
   | `name` | The cell in a few words, for links |
   | `title` | At most 60 characters, the cell first, with "3D" and what makes this one worth opening |
   | `desc` | 110 to 165 characters. This is the text under the title in search results |
   | `data_title` | Title of its data page. Say how the real cell was seen, such as electron microscopy |
   | `same` | Its Wikipedia article, which tells a search engine what the page is about |
   | `about` | Two short paragraphs: what the cell is, then what in the model was measured and what is drawn |
   | `[[ask]]` | A question people type into a search engine and a plain answer. At least three |
   | `[card]` | Optional camera for the share picture, see `scripts/build_cards.py` |

   Write `{molecules}`, `{kinds}` or `{n:Name of a molecule}` for counts. They are filled in from the scene.
   Say nothing its data page, tour or scene does not support (rule S4).

2. Take the picture with the viewer running, then look at it: `python3 scripts/build_cards.py <cell>`.
3. `python3 scripts/build_pages.py` says what is missing. `scripts/check_quality.py <cell>` includes the same checks.

The guided tour's everyday captions become "What you can see", so a good tour is also good text to be found by.

## After a deploy

    python3 scripts/check_site.py https://<the public address>

Search engines find a new page through the sitemap, within days or weeks. Google Search Console and Bing Webmaster
Tools show whether a page was found, what people searched for and what went wrong. Only the owner of the domain can
open them. Submit `sitemap.xml` there once, and look again a few weeks after a cell is added.
