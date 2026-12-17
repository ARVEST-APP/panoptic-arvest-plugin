# PanopticArvest

A [Panoptic](https://github.com/CERES-Sorbonne/Panoptic) plugin for your [Arvest](https://arvest.app)
account. A plain plugin: it works with Panoptic as it is, with no change to Panoptic.

## Overview

| What | Where in Panoptic | What it does |
|---|---|---|
| **Open Arvest** | Settings › Extensions › PanopticArvest | Opens a local page: connect to Arvest, browse your photo documents by folder, add some to the project (downloaded and imported, each linked to its Arvest document) |
| **Send to Arvest** | Selection bar › Execute | Writes a value in the selected images' Arvest documents' data, from the **source** you choose: the clusters shown, a property, the scores of the last semantic search, or the positions in the spatial view |
| **Open as Arvest project** | Selection bar › Execute | Opens the selected images in Arvest's project editor, placed as in the spatial view, or grouped by cluster, or in one group |

Both act only on the selected images. Images not in Arvest yet are added to your account as
documents first (optional). Values go into each document's data (Arvest's Data tab), under a
name you choose; the document's other data is kept, and running again updates the values without
adding duplicates.

Requires Panoptic (Python 3.10+). Semantic search scores need
[PanopticML](https://github.com/CERES-Sorbonne/PanopticML). It always talks to the live Arvest
(api.arvest.app).

## Quick start

1. Install the plugin (below) and restart Panoptic.
2. Settings › Extensions › PanopticArvest › **Open Arvest**: connect, and add some documents.
3. Cluster your images (a group's Cluster button), or run a semantic search, or open a spatial view.
4. Select images (to take a whole cluster, the round check left of its name), then **Execute** in
   the selection bar › **Send to Arvest**, choose the source and the data name, and run it.
   In Arvest, each document's Data tab shows the value.
5. Or **Execute** › **Open as Arvest project**: Arvest's editor opens with the documents in place.

## Adding from Arvest

**Open Arvest**: a button in Panoptic's Settings › Extensions › PanopticArvest. It opens a page in
your browser, served by the plugin on this computer only: connect with your Arvest email and
password, browse your documents by Arvest folder, select some and **Add to the project**. A photo
document's images (every page of it) are downloaded into the project, under
`<project>/plugin_data/panopticarvest/Arvest/<Arvest folder>/`, named `Title [document id].jpg`
(`… p2.jpg` for the next pages), then imported like a local folder. Each image gets an **Arvest**
property: the link to its document in Arvest. Documents already in the project are marked and
cannot be picked again.

## Sending to Arvest

Select images, then **Execute** in the selection bar › **Send to Arvest**, and choose the
**Source**:

- **Clusters** (the default): each image's cluster as Panoptic shows it, "Cluster 3" giving 3, and
  a sub-cluster (a cluster clustered again) "3.1". No need to save the clusters: the plugin keeps
  what the clustering (PanopticML's or another plugin's) returned to Panoptic. Moving images
  between clusters by hand, merging or renaming them is not seen; after restarting Panoptic,
  cluster again. Data name by default: `cluster`.
- **Property**: a property's value: tags give their names, numbers and text as they are. Saved
  clusters (**Save the clusters in a new property**, "Clustering") give their number
  (`Clustering_4.2` gives 2). Data name by default: the property's name. The field starts on
  Panoptic's first property, `id` (each image's own number in Panoptic): pick the one you want.
- **Semantic search**: the scores (0 to 1) of the last semantic search run in Panoptic's search
  bar (Search › Semantic). The plugin does not search again: it keeps the scores PanopticML
  returned to the search bar. Run the search first, then send; after restarting Panoptic, run it
  again. Selected images the search gave no score get no value. Data name by default:
  `semantic_search_<the search>`.
- **Spatial view position**: each image's x and y in the spatial view, as `<name>_x` and
  `<name>_y` (the map's name by default). In grid layout, the column and the row (rows counted
  upward, like y on the map); otherwise the map's coordinates (times the view's spread). It reads
  the view as Panoptic last saved it; give the map's name when spatial views show different maps.

The images not in Arvest yet become documents of your account, in the Arvest folder you give
(`Panoptic` by default; untick *Add missing* to skip them). Each is marked with its image's sha1
(`panoptic_sha1` in its metadata), so later runs, from any project, find it instead of adding it
twice; it also gets the **Arvest** link property. An image is "in Arvest" when it was imported
from Arvest or added by this plugin. Progress shows in Panoptic's tasks; the last step says how
many were added, updated, unchanged, not in Arvest or failed.

**Use the selection bar's Execute** (top right, next to the number of selected images). Panoptic
also lists these functions in the Execute of a group's line: a plugin cannot choose between the
two. That one is for clustering: Panoptic sends every image of the group, then reports "the
function returned no groups". To send a whole cluster, select it (the round check left of its
name), then use the selection bar.

## Opening as an Arvest project

Select images, then **Execute** in the selection bar › **Open as Arvest project**. Arvest's project
editor opens in your browser with their documents on its canvas:

- **As in the spatial view**: placed as the spatial view shows them, brought together so they are
  not far apart. In grid layout, each in its cell, the empty rows and columns left out. Otherwise
  the map's positions are normalized: far-off images pulled in, the empty stretches between clumps
  closed up (each axis half its real position, half its rank), the whole fitted to a canvas the
  documents fill, then pushed apart where they would cover each other. Neighbours on the map stay
  neighbours, but distances are not kept exactly.
- **By cluster**: each cluster laid out on its own, as a group of the workspace ("Cluster 3", in
  the playground's colours), the clusters side by side. Images in no cluster come last, ungrouped.
- **In one group**: in rows, as one group, "From Panoptic".
- **Automatic** (the default): as in the spatial view when a spatial view is shown (and has the
  images), else by cluster when they are clustered, else in one group.

Each document is a box of its image's shape, as the playground's own "Open in a project" places
them (its `arrange.js`, ported), fitted to the document once it opens. A document of several
pages takes the place of its first image. As with sending, images not in Arvest yet are added
first (untick *Add missing* to leave them out).

The project is saved already framed (zoomed out on all its documents), and the editor opens once
Arvest gives the project back as made, a couple of seconds later: opened at once, the editor
could show it before it was all there, without zooming out.

It makes a project in your account (titled with this Panoptic project's name and the date, or the
title you give): the live Arvest editor only opens saved projects. Delete it in Arvest if you do
not keep it.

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

- `plugin.py`: the plugin, its actions (Open Arvest, Send to Arvest, Open as Arvest project) and their tasks.
- `arrange.py`: where documents go in a project (the playground's `arrange.js`, ported).
- `recorder.py`: keeps what Panoptic's clusterings and semantic searches returned.
- `web.py`, `page.html`: the Arvest page.
- `panoptic_bridge.py`: what the plugin reads from Panoptic beyond the plugin interface (the
  project, to import a folder; properties' values; the spatial views' state, and Panoptic's grid
  layout ported from `GridLayout.ts`).
- `arvest_session.py`: the Arvest connection, the document list and its cache, adding documents
  and setting their data.
- `assets/SteinbeckItalic.woff`: Arvest's font (Steinbeck, by Roman Gornitsky / The Temporary
  State, as the Arvest playground uses it), for the logo's A.
