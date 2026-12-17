# PanopticArvest

A [Panoptic](https://github.com/CERES-Sorbonne/Panoptic) plugin for your [Arvest](https://arvest.app)
account. A plain plugin: it works with Panoptic as it is, with no change to Panoptic.

## Overview

| What | Where in Panoptic | What it does |
|---|---|---|
| **Open Arvest** | Settings › Extensions › PanopticArvest (also Execute) | Opens a local page: connect to Arvest, browse your photo documents by folder, add some to the project (downloaded and imported, each linked to its Arvest document) |
| **Send to Arvest** | Selection bar › Execute | Writes a property's value (saved clusters give the cluster number, tags their names, numbers and text as they are) into the selected images' Arvest documents |
| **Send a semantic search to Arvest** | Selection bar › Execute | Searches the selection by text (PanopticML) and writes each score as `semantic_search_<search>` |
| **Send spatial view positions to Arvest** | Selection bar › Execute | Writes each image's x and y in the spatial view (grid column and row, or map coordinates) |

The three sends only act on the selected images. Images not in Arvest yet are added to your
account as documents first (optional). Values go into each document's data (Arvest's Data tab),
under names you choose; the document's other data is kept, and running again updates the values
without adding duplicates.

Requires Panoptic (Python 3.10+). The semantic search needs
[PanopticML](https://github.com/CERES-Sorbonne/PanopticML) and its vectors. It always talks to
the live Arvest (api.arvest.app).

## Adding from Arvest

**Open Arvest**: a button in Panoptic's settings › Extensions › PanopticArvest (also in Execute).
It opens a page in your browser, served by the plugin on this computer only: connect with your
Arvest email and password, browse your documents by Arvest folder, select some and **Add to the
project**. A photo document's images (every page of it) are downloaded into the project, under
`<project>/plugin_data/panopticarvest/Arvest/<Arvest folder>/`, named `Title [document id].jpg`
(`… p2.jpg` for the next pages), then imported like a local folder. Each image gets an **Arvest**
property: the link to its document in Arvest. Documents already in the project are marked and
cannot be picked again.

## Sending to Arvest

Select images, then **Execute** in the selection bar, and choose:

- **Send to Arvest**: a property's value, under the data name you give (the property's name by
  default). Saved clusters (a group's **Save the clusters in a new property**, "Clustering") give
  each image its cluster's number (`Clustering_4.2` gives 2); other tags give their names, numbers
  and text as they are.
- **Send a semantic search to Arvest**: searches the selection by text, as Panoptic's search bar
  does (it needs [PanopticML](https://github.com/CERES-Sorbonne/PanopticML) and its vectors), and
  sends each image's score (0 to 1) as `semantic_search_<the search>`. Images under *Min
  similarity* get no value.
- **Send spatial view positions to Arvest**: each image's position in the spatial view, as
  `<map>_x` and `<map>_y`. In grid layout, the column and the row (rows counted upward, like y on
  the map); otherwise the map's coordinates (times the view's spread). It reads the view as
  Panoptic last saved it; give the map's name when several views show different maps.

Only the selected images are sent. The ones not in Arvest yet become documents of your account, in
the Arvest folder you give (`Panoptic` by default; untick *Add missing* to skip them). Each is
marked with its image's sha1 (`panoptic_sha1` in its metadata), so later runs, from any project,
find it instead of adding it twice; it also gets the **Arvest** link property. Values already in a
document's data are updated; its other data is kept. An image is "in Arvest" when it was imported
from Arvest or added by this plugin. Progress shows in Panoptic's tasks; the last step says how
many were added, updated, unchanged, not in Arvest or failed.

**Use the selection bar's Execute** (top right, next to the number of selected images). The
Execute on a group's line, a cluster card or the spatial view's groups is for clustering:
Panoptic sends the function every image of that group, and then reports "the function returned
no groups". To send a whole cluster, select it (the round check left of its name), then use the
selection bar.

## Install

```bash
panoptic plugins add PanopticArvest --source /path/to/panoptic-arvest-plugin --type path
```

or from Panoptic's plugin settings. `requirements.txt` installs
[arvestapi](https://github.com/ARVEST-APP/arvest-api).

## What it keeps

In Panoptic's own folder (next to `panoptic.db`, `~/.panoptic` by default), `plugin_data/arvest/`:

- `session.json`: the access token Arvest gave at login (never the password), readable by you
  only. **Disconnect** on the Arvest page deletes it.
- `documents.json`: what was read from each document version (its kind, its pages' image
  addresses, its thumbnail), so each manifest is read once.
- `thumbs/`: the small images shown while browsing.

The connection is shared by every Panoptic project. It always uses the live Arvest
(api.arvest.app). Only documents whose pages are all images are listed.

The Arvest page listens on 127.0.0.1 only, on a free port, behind a secret in its address; it
answers only requests naming that address, and its actions are JSON requests (another web site
cannot make your browser send them).

## Files

- `plugin.py`: the plugin, its actions (Open Arvest, the three sends), the download and send tasks.
- `web.py`, `page.html`: the Arvest page.
- `panoptic_bridge.py`: what the plugin reads from Panoptic beyond the plugin interface (the
  project, to import a folder; properties' values; the spatial views' state, and Panoptic's grid
  layout ported from `GridLayout.ts`).
- `arvest_session.py`: the Arvest connection, the document list and its cache, adding documents
  and setting their data.
- `assets/SteinbeckItalic.woff`: Arvest's font (Steinbeck, by Roman Gornitsky / The Temporary
  State, as the Arvest playground uses it), for the logo's A.
