# Evidence pages

Every cell has a page that shows real data beside the model. It opens from **Real data** in the toolbar and from
Info, locally and on the public site. `evidence/index.html` lists them all. Rule F14 in
[QUALITY.md](QUALITY.md) fails a cell that has none, and `scripts/build_site.sh` packages the pages of public
cells only.

## What a page has to do

- Show real microscopy of that cell type beside the model, at the same width, with scale bars taken from the scan.
  Where the model was built from the scan, cut both at the same place.
- Say whether a match was built in or left free. A model that copies a scan is not tested by it.
- Say where the two differ, in plain words.
- List what is drawn.
- Name every source with a link and a license. Use pictures only if their license allows a public site. If that
  is not settled, set `hold = "why"`: the page works locally, and F14 fails if the cell is made public.
- Read like the rest of Holocyte: short sentences for someone who is not a biologist, nobody speaking as "I",
  no links to private pages.

## Making one

1. Find a scan. Good places, all free to reuse with credit:
   [CryoET Data Portal](https://cryoetdataportal.czscience.com) (CC0), [EMPIAR](https://www.ebi.ac.uk/empiar/) (CC0),
   [EMDB](https://www.ebi.ac.uk/emdb/) (free to reuse with credit), [OpenOrganelle](https://openorganelle.janelia.org) (CC BY 4.0),
   [NeuroMorpho.Org](https://neuromorpho.org) (credit the archive and the paper).
2. Write `config/evidence/<cell>.toml`. Copy the closest existing one. The page's text comes first. Below it,
   each `[[scan]]` is a picture of the real cell and each `[[view]]` a camera on the model.
3. Make the pictures, with the local server running:

       python3 scripts/evidence_scans.py <cell>       downloads only the slices it needs
       python3 scripts/evidence_views.py <cell>       again whenever the cell changes
       python3 scripts/evidence_measure.py            optional: sizes measured from the same scans

4. Build and check: `python3 scripts/build_evidence.py`, then `scripts/check_quality.py <cell>`.
5. Look at the page on a wide screen and a phone, and sign D7 in `config/quality_signoff.json`.

## Fields

| Field | Meaning |
|---|---|
| `title`, `lede`, `short`, `checked` | Heading, opening lines, line on the index, date the page was last checked |
| `cover` | Two pictures for the index, real first |
| `not_measured` | Pairs of name and explanation, at least three |
| `[[section]]` | `heading`, `text`, then any of `pair`, `figure`, `stats`, `head` with `rows`, `differ`, `note` |
| `[[section.pair]]` | `real` and `model` pictures, each with `_alt` and `_text` |
| `[[source]]` | `text`, `name`, `url`, `license` |
| `[[scan]]` | `kind` names a function in `scripts/evidence_scans.py`; `crop`, `turn`, `angle`, `smooth` and `bar` finish the picture |
| `[[view]]` | `target`, `field` (nm across), `turn`, `cut`, `wait`, `bar`, `landmark` for a Featured View, or `stop` for the molecule at a tour stop |

Text may hold simple HTML such as links. `config/evidence/measured.json` keeps the numbers measured again from
the scans, with how each was done.

The heart, colon and platelet pictures were made before these scripts, by `scripts/measure_heart_em.py`,
`scripts/measure_colon_em.py` and `scripts/measure_platelet_em.py`, and by hand from the viewer. The platelet's real
pictures now come from the paper's own figure (`scripts/platelet_pictures.py`), because the scans state no license.
