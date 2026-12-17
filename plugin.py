# No `from __future__ import annotations`: Panoptic's action registry reads real annotation classes.
import base64
import hashlib
import os
import re
import threading
import time
import webbrowser
from enum import Enum
from pathlib import Path
from urllib.parse import urlparse

from panoptic.core.databases.data.models import DataCommit, Sha1Value
from panoptic.core.plugin.plugin import APlugin
from panoptic.core.task.task import Task
from panoptic.models.action_models import ActionContext, ActionResult, Notif, NotifType, PropertyId

from . import arrange
from . import panoptic_bridge as bridge
from . import recorder
from .arvest_session import SHA1_MARK, ArvestError, get_session
from .web import PageServer

#: The project's folder holding what was added from Arvest (one subfolder per Arvest folder)
ROOT_NAME = 'Arvest'
#: Arvest's own colour (the playground's --primary)
ARVEST_PURPLE = '#800080'
#: Property linking each image to its document in Arvest
LINK_PROPERTY = 'Arvest'
#: The document id in a downloaded file's name: "Title [123].jpg", "Title [123] p2.jpg"
ID_IN_NAME = re.compile(r'\[(\d+)\](?: p\d+)?\.\w+$')
IMAGE_EXT = ('.jpg', '.jpeg', '.png', '.gif', '.webp', '.tif', '.tiff', '.jp2', '.bmp', '.avif')
FOLDER_HELP = 'Arvest folder for the images not in Arvest yet'
ADD_HELP = 'add the images that are not in Arvest yet as documents (else they are skipped)'


def _safe(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '_', name or '').strip(' .')
    return name[:120] or 'untitled'


def _ext(url: str, data: bytes) -> str:
    ext = os.path.splitext(urlparse(url).path)[1].lower()
    if ext in IMAGE_EXT:
        return ext
    sniff = {b'\xff\xd8': '.jpg', b'\x89P': '.png', b'GI': '.gif', b'RI': '.webp', b'II': '.tif', b'MM': '.tif'}
    return sniff.get(data[:2], '.jpg')


class Source(Enum):
    """What Send to Arvest writes in the documents' data (the values show in Panoptic's drop-down)."""
    clusters = 'Clusters'
    property = 'Property'
    search = 'Semantic search'
    map = 'Spatial view position'


class Layout(Enum):
    """How Open as Arvest project places the documents."""
    auto = 'Automatic'
    map = 'As in the spatial view'
    clusters = 'By cluster'
    group = 'In one group'


#: The playground's group colours (its workspace_editor/group.js)
GROUP_COLOURS = ['#800080', '#e4572e', '#f0a202', '#2e9e5b', '#1f7a8c', '#3d5a80', '#c2185b', '#6d4c41']


def _error(message: str) -> ActionResult:
    return ActionResult(notifs=[Notif(type=NotifType.ERROR, name='Arvest', message=message)])


class ArvestPlugin(APlugin):
    """Your Arvest (arvest.app) account in Panoptic. "Open Arvest" (below) opens a page to connect, browse your
    photo documents and add some to this project. "Send to Arvest" (the selection bar's Execute) writes, in the
    selected images' Arvest documents' data: their clusters, a property, the scores of the last semantic search,
    or their positions in the spatial view. "Open as Arvest project" opens them in Arvest's project editor, placed
    as in the spatial view, or by cluster."""

    def __init__(self, name: str, project, plugin_path: str):
        super().__init__(name=name, project=project, plugin_path=plugin_path)
        self.root = self.data_path / ROOT_NAME
        self._lock = threading.Lock()
        self._links: dict = {}   # sha1 -> the document's Arvest page, written after the import
        self.page = PageServer(self)
        self.recorder = recorder.watch(self.project._actions, self._sha1s_of)
        self.project.on_import_complete(self._on_import)
        self._action(self.open_arvest, ['settings'], 'Open Arvest')
        self._action(self.send_to_arvest, ['execute'], 'Send to Arvest', visible_if={
            'property': {'source': [Source.property.value]},
            'map_name': {'source': [Source.map.value]},
        })
        self._action(self.open_as_project, ['execute'], 'Open as Arvest project', visible_if={
            'map_name': {'layout': [Layout.auto.value, Layout.map.value]},
        })

    def _sha1s_of(self, instance_ids) -> dict:
        return {i.id: i.sha1 for i in self.project.get_instances(id=list(instance_ids))}

    def _action(self, fn, hooks, label, visible_if=None):
        desc = self.add_action_easy(fn, hooks, visible_if=visible_if)
        desc.label = label

    def _stop(self):
        self.page.stop()

    @property
    def session(self):
        return get_session()

    def logo_svg(self) -> bytes:
        """Arvest's A (its font, Steinbeck, and its purple) in a box. The font goes inside the SVG: an image
        cannot load one from elsewhere."""
        font = base64.b64encode((Path(__file__).parent / 'assets' / 'SteinbeckItalic.woff').read_bytes()).decode()
        return f'''<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">
<style>@font-face {{ font-family: "Steinbeck"; src: url(data:font/woff;base64,{font}) format("woff"); }}</style>
<rect x="2" y="2" width="60" height="60" rx="10" fill="#fff" stroke="{ARVEST_PURPLE}" stroke-width="3.5"/>
<text x="31" y="34" text-anchor="middle" dominant-baseline="central" font-family="Steinbeck, serif"
 font-size="44" fill="{ARVEST_PURPLE}">A</text>
</svg>'''.encode()

    # ------------------------------------------------------------------ the page: adding from Arvest

    def open_arvest(self, context: ActionContext) -> ActionResult:
        """Open Arvest: browse your documents and add some to this project"""
        url = self.page.url
        try:
            opened = webbrowser.open(url)
        except Exception:
            opened = False
        if not opened:
            return ActionResult(notifs=[Notif(type=NotifType.INFO, name='Arvest',
                                              message=f'Open this address in your browser: {url}')])
        return ActionResult()

    def page_status(self) -> dict:
        return {**self.session.status(), 'project': bridge.find_project(self.project.base_path)[1]}

    def page_login(self, email, password) -> dict:
        self.session.login(email, password)
        return self.page_status()

    def page_logout(self) -> dict:
        self.session.logout()
        return self.page_status()

    def page_browse(self, folder: str) -> dict:
        folder = (folder or '').strip('/')
        docs = self.session.documents()
        imported = self._imported_ids()
        prefix = folder + '/' if folder else ''
        sub: dict = {}
        items = []
        for d, info in docs:
            f = d.folder.strip('/')
            if f == folder:
                items.append({'id': str(d.id), 'name': d.title or f'#{d.id}', 'pages': len(info['pages']),
                              'imported': str(d.id) in imported})
            elif f.startswith(prefix) or not folder:
                child = f[len(prefix):].split('/')[0]
                sub[child] = sub.get(child, 0) + 1
        parents = [{'path': '', 'name': ROOT_NAME}]
        parts = folder.split('/') if folder else []
        for i, p in enumerate(parts):
            parents.append({'path': '/'.join(parts[:i + 1]), 'name': p})
        return {
            'folder': folder,
            'parents': parents,
            'folders': [{'path': prefix + n, 'name': n, 'count': c} for n, c in sorted(sub.items(), key=lambda x: x[0].lower())],
            'items': sorted(items, key=lambda i: i['name'].lower()),
        }

    def page_import(self, ids: list) -> dict:
        docs = [self.session.document(i) for i in dict.fromkeys(ids)]
        if not docs:
            raise ArvestError('Choose some documents first.')
        task = self.project.add_task(DownloadTask(self, docs))
        return {'task_id': task.id}

    # ------------------------------------------------------------------ Execute: sending to Arvest

    def _check_session(self):
        """An error result when not connected to Arvest, else None."""
        if not self.session.status()['connected']:
            return _error('Connect to Arvest first: "Open Arvest", in Settings › Extensions › PanopticArvest.')
        try:
            self.session.client()
        except ArvestError as e:
            return _error(f'{e} ("Open Arvest", in Settings › Extensions › PanopticArvest)')
        return None

    def _send(self, context, values: dict, folder: str, add_missing: bool, what: str) -> ActionResult:
        task = self.project.add_task(SendTask(self, context.instance_ids, values, (folder or '').strip(' /'),
                                              add_missing, what))
        return ActionResult(task_id=task.id)

    def send_to_arvest(self, context: ActionContext, source: Source = Source.clusters, property: PropertyId = None,
                       map_name: str = '', name: str = '', folder: str = 'Panoptic',
                       add_missing: bool = True) -> ActionResult:
        """Write a value in the selected images' Arvest documents' data (Arvest's Data tab)
        @source: what to write: the clusters shown (their numbers), a property, the last semantic search's scores, or x and y in the spatial view
        @property: the property to send
        @map_name: the map, if spatial views show different ones (empty: the one shown)
        @name: data field name in Arvest (empty: cluster, the property's or map's name, or semantic_search_<search>)
        @folder: Arvest folder for the images not in Arvest yet
        @add_missing: add the images that are not in Arvest yet as documents (else they are skipped)
        """
        if not context.instance_ids:
            return _error('Select the images to send first, then use Execute in the selection bar.')
        if (problem := self._check_session()) is not None:
            return problem
        source = Source(source)
        name = (name or '').strip()
        try:
            if source == Source.clusters:
                values, what = self._cluster_values(context, name)
            elif source == Source.search:
                values, what = self._search_values(context, name)
            elif source == Source.map:
                values, what = self._map_values(context, (map_name or '').strip(), name)
            else:
                values, what = self._property_values(context, property, name)
        except ArvestError as e:
            return _error(str(e))
        return self._send(context, values, folder, add_missing, what)

    def _cluster_values(self, context, name):
        """The clusters Panoptic shows (its last clusterings): not computed again here."""
        clusters = self.recorder.clusters.values(context.instance_ids)
        if not clusters:
            raise ArvestError('None of the selected images is in a cluster: cluster them in Panoptic first '
                              '(a group\'s Cluster button), then send again.')
        name = name or 'cluster'
        sha1_of = self._sha1s_of(clusters)
        values = {}
        for iid, number in clusters.items():
            values.setdefault(sha1_of[iid], {name: number})
        return values, f'clusters as "{name}"'

    def _property_values(self, context, property, name):
        prop = next(iter(self.project.get_properties(id=property)), None) if property is not None else None
        if prop is None:
            raise ArvestError('Choose the property to send.')
        name = name or prop.name
        instances = self.project.get_instances(id=context.instance_ids)
        values = {sha1: {name: v} for sha1, v in bridge.property_values(self.project, prop, instances).items()}
        return values, f'{prop.name} as "{name}"'

    def _search_values(self, context, name):
        """The scores of the last semantic search Panoptic ran (its search bar): not searched again here."""
        search = self.recorder.searches.latest()
        if search is None:
            raise ArvestError('No semantic search yet: run one in the search bar (Semantic), then send again.')
        name = name or f'semantic_search_{search["text"]}'
        wanted = {i.sha1 for i in self.project.get_instances(id=context.instance_ids)}
        values = {s: {name: round(v, 3)} for s, v in search['scores'].items() if s in wanted}
        if not values:
            raise ArvestError(f'The search "{search["text"]}" gave no score to the selected images.')
        return values, f'the scores of "{search["text"]}" as "{name}"'

    def _view_positions(self, map_name, required=True):
        """(map, view, sha1 -> (x, y)) of the spatial view shown (or of the map named); None, or an error when
        `required`, when there is none."""
        maps = {m.id: m for m in self.project.get_maps()}
        views = [v for v in bridge.spatial_views(self.project.base_path) if v['map'] in maps]
        if map_name:
            chosen = [m for m in maps.values() if m.name == map_name]
            if not chosen:
                raise ArvestError(f'No map named "{map_name}". Maps: {", ".join(m.name for m in maps.values()) or "none"}.')
            the_map = chosen[0]
            view = next((v for v in views if v['map'] == the_map.id), {})
        else:
            shown = list(dict.fromkeys(v['map'] for v in views))
            if not shown:
                if not required:
                    return None
                raise ArvestError('No spatial view shows a map: open one, or give the map\'s name.')
            if len(shown) > 1:
                raise ArvestError('Spatial views show different maps: give the map\'s name '
                                  f'({", ".join(maps[i].name for i in shown)}).')
            the_map = maps[shown[0]]
            view = next(v for v in views if v['map'] == the_map.id)
        data = list(the_map.data or [])
        if the_map.key == 'id':   # a map of instances: its points are named by instance id
            sha1_of = {i.id: i.sha1 for i in self.project.get_instances(id=list(data[0::3]))}
            data = [sha1_of.get(v, v) if k % 3 == 0 else v for k, v in enumerate(data)]
        positions = bridge.map_positions(data, view.get('layout', 'scatter'),
                                         view.get('density', bridge.DEFAULT_GRID_DENSITY), view.get('spread', 1))
        return the_map, view, positions

    def _map_values(self, context, map_name, name):
        the_map, view, positions = self._view_positions(map_name)
        base = name or the_map.name
        x_name, y_name = f'{base}_x', f'{base}_y'
        wanted = {i.sha1 for i in self.project.get_instances(id=context.instance_ids)}
        values = {s: {x_name: x, y_name: y} for s, (x, y) in positions.items() if s in wanted}
        layout = 'grid cells' if view.get('layout') == 'grid' else 'map coordinates'
        return values, f'{the_map.name} ({layout}) as "{x_name}", "{y_name}"'

    # ------------------------------------------------------------------ Execute: a project in Arvest

    def open_as_project(self, context: ActionContext, layout: Layout = Layout.auto, map_name: str = '',
                        title: str = '', folder: str = 'Panoptic', add_missing: bool = True) -> ActionResult:
        """Open the selected images in Arvest's project editor, placed as Panoptic shows them. It makes a project in your account
        @layout: Automatic: as in the spatial view when one is shown, else by cluster when they are clustered, else in one group
        @map_name: the map, if spatial views show different ones (empty: the one shown)
        @title: the project's title (empty: this Panoptic project's name and the date)
        @folder: Arvest folder for the images not in Arvest yet
        @add_missing: add the images that are not in Arvest yet as documents (else they are left out)
        """
        if not context.instance_ids:
            return _error('Select the images first, then use Execute in the selection bar.')
        if (problem := self._check_session()) is not None:
            return problem
        layout = Layout(layout)
        instances = self.project.get_instances(id=context.instance_ids)
        wanted = {i.sha1 for i in instances}
        plan = {'mode': 'group'}
        try:
            if layout in (Layout.auto, Layout.map):
                got = self._view_positions((map_name or '').strip(), required=layout == Layout.map)
                if got is not None:
                    the_map, view, positions = got
                    positions = {s: p for s, p in positions.items() if s in wanted}
                    if positions:
                        plan = {'mode': 'map', 'positions': positions, 'grid': view.get('layout') == 'grid',
                                'what': f'as in the spatial view ({the_map.name})'}
                    elif layout == Layout.map:
                        raise ArvestError(f'None of the selected images is on the map {the_map.name}.')
            if plan['mode'] == 'group' and layout in (Layout.auto, Layout.clusters):
                clusters = self.recorder.clusters.values(context.instance_ids)
                if clusters:
                    sha1_of = {i.id: i.sha1 for i in instances}
                    by_sha1 = {}
                    for iid, number in clusters.items():
                        by_sha1.setdefault(sha1_of[iid], number)
                    plan = {'mode': 'clusters', 'clusters': by_sha1, 'what': 'by cluster'}
                elif layout == Layout.clusters:
                    raise ArvestError('None of the selected images is in a cluster: cluster them in Panoptic first.')
        except ArvestError as e:
            return _error(str(e))
        plan.setdefault('what', 'in one group')
        name = bridge.find_project(self.project.base_path)[1] or 'Panoptic'
        title = (title or '').strip() or f'{name} (Panoptic, {time.strftime("%Y-%m-%d %H:%M")})'
        task = self.project.add_task(ProjectTask(self, context.instance_ids, plan, title, (folder or '').strip(' /'),
                                                 add_missing))
        return ActionResult(task_id=task.id)

    def aspects_of(self, sha1s) -> dict:
        """sha1 -> width / height, from the size Panoptic read of each image file."""
        out = {}
        for f in self.project.get_files():
            if f.sha1 in sha1s and f.sha1 not in out and getattr(f, 'width', None) and getattr(f, 'height', None):
                out[f.sha1] = f.width / f.height
        return out

    # ------------------------------------------------------------------ the project's side

    def _imported_ids(self) -> set:
        root = str(self.root)
        folders = [f.id for f in self.project.get_folders() if f.path and (f.path == root or f.path.startswith(root + os.sep))]
        if not folders:
            return set()
        return {m.group(1) for f in self.project.get_files(folder_id=folders) if (m := ID_IN_NAME.search(f.name))}

    def _arvest_docs_of(self, sha1s: set, docs: list) -> dict:
        """sha1 -> the Arvest document it is: imported from Arvest ("… [id].jpg") or added by this plugin (marked)."""
        by_id = {str(d.id): d for d in docs}
        found = {}
        for d in docs:
            mark = d._meta.get(SHA1_MARK)
            if mark in sha1s:
                found[mark] = d
        root = str(self.root)
        folders = [f.id for f in self.project.get_folders() if f.path and (f.path == root or f.path.startswith(root + os.sep))]
        if folders:
            for f in self.project.get_files(folder_id=folders):
                m = ID_IN_NAME.search(f.name)
                if f.sha1 in sha1s and m and m.group(1) in by_id:
                    found.setdefault(f.sha1, by_id[m.group(1)])
        return found

    def _on_import(self, root_folder_id=None):
        with self._lock:
            links, self._links = self._links, {}
        self._write_links(links)

    def _write_links(self, links: dict):
        if not links:
            return
        prop = next(iter(self.project.get_properties(name=LINK_PROPERTY)), None)
        if prop is None:
            prop = self.project.add_property(LINK_PROPERTY, 'url', 'sha1', readonly=True)
        self.project.apply_commit(DataCommit(sha1_values=[
            Sha1Value(property_id=prop.id, sha1=sha1, value=url) for sha1, url in links.items()
        ]))


class DownloadTask(Task):
    """Downloads the documents' images into the project's Arvest folder, then imports that folder."""

    def __init__(self, plugin: ArvestPlugin, docs: list):
        super().__init__()
        self.plugin = plugin
        self.docs = docs
        self.name = 'Arvest: add'

    def start(self):
        self.state.total = sum(max(len(info['pages']), 1) for _, info in self.docs)
        self.set_step('Downloading from Arvest')
        links = {}
        for d, info in self.docs:
            folder = self.plugin.root.joinpath(*[_safe(p) for p in d.folder.strip('/').split('/') if p])
            folder.mkdir(parents=True, exist_ok=True)
            base = f'{_safe(d.title)} [{d.id}]'
            pages = info['pages']
            if not pages:
                self.state.failed += 1
            for n, url in enumerate(pages, 1):
                if self.is_cancelled():
                    return
                try:
                    data = self.plugin.session.fetch(url)
                    name = base + (f' p{n}' if len(pages) > 1 else '') + _ext(url, data)
                    path = folder / name
                    if not path.exists():
                        tmp = path.with_name(name + '.part')
                        tmp.write_bytes(data)
                        tmp.replace(path)
                    links[hashlib.sha1(data).hexdigest()] = d.view_url()
                except Exception as e:
                    print(f'Arvest: {d.title!r} page {n}: {e}')
                    self.state.failed += 1
                self.state.done += 1
                self._notify()
        with self.plugin._lock:
            self.plugin._links.update(links)
        if links and not bridge.import_folder(self.plugin.project.base_path, self.plugin.root):
            self.set_step('Downloaded, not imported', f'Panoptic did not give the project: add {self.plugin.root} as a local folder')


class ArvestTask(Task):
    """A task that needs the selected images' documents in Arvest: finds them, and adds the missing ones
    (when asked) as documents of the account."""

    def __init__(self, plugin, instance_ids: list, folder: str, add_missing: bool):
        super().__init__()
        self.plugin = plugin
        self.instance_ids = instance_ids
        self.folder = folder
        self.add_missing = add_missing

    def start(self):
        try:
            self._run()
        except ArvestError as e:
            self.set_step('Stopped', str(e))

    def _documents(self):
        """(file_of: sha1 -> file id, found: sha1 -> document, added, failed); None when cancelled."""
        project, session = self.plugin.project, self.plugin.session
        self.set_step('Reading Arvest')
        file_of = {}
        for inst in project.get_instances(id=self.instance_ids):
            file_of.setdefault(inst.sha1, inst.file_id)
        docs = session.all_documents(refresh=True)
        found = self.plugin._arvest_docs_of(set(file_of), docs)

        missing = [h for h in file_of if h not in found] if self.add_missing else []
        self.state.total = len(missing)
        self._notify()
        added, failed, links = 0, 0, {}
        if missing:
            self.set_step('Adding to Arvest', f'{len(missing)} images')
            names = {f.id: f.name for f in project.get_files(id=list({file_of[h] for h in missing}))}
            with project._data_reader() as reader:
                refs = {h: reader.resolve_image_ref(h) for h in missing}
            for h in missing:
                if self.is_cancelled():
                    return None
                ref = refs.get(h) or {}
                source = ref.get('path') if ref.get('kind') == 'local' else ref.get('url')
                title = os.path.splitext(os.path.basename(names.get(file_of[h], '') or h))[0]
                doc = None
                if source:
                    try:
                        doc = session.add_document(source, title, self.folder, h)
                    except Exception as e:
                        print(f'Arvest: adding {title!r} failed: {e}')
                if doc is None:
                    failed += 1
                    self.state.failed += 1
                else:
                    found[h] = doc
                    links[h] = doc.view_url()
                    added += 1
                self.state.done += 1
                self._notify()
            self.plugin._write_links(links)
        return file_of, found, added, failed


class SendTask(ArvestTask):
    """Adds the images missing from Arvest (when asked), then merges their values into their documents' data."""

    def __init__(self, plugin, instance_ids: list, values: dict, folder: str, add_missing: bool, what: str):
        super().__init__(plugin, instance_ids, folder, add_missing)
        self.values = values        # sha1 -> {data field: value}
        self.name = f'Arvest: send {what}'

    def _run(self):
        session = self.plugin.session
        got = self._documents()
        if got is None:
            return
        file_of, found, added, failed = got

        # one write per document (a document of several pages takes its first image's values)
        todo = {}
        for h, vals in self.values.items():
            if h in found and h in file_of:
                todo.setdefault(found[h].id, (found[h], vals))
        self.set_step('Writing data in Arvest', ', '.join(sorted({k for _, v in todo.values() for k in v})))
        self.state.total += len(todo)
        self._notify()
        updated = unchanged = 0
        for doc, vals in todo.values():
            if self.is_cancelled():
                return
            if all(doc.data.get(k) == v for k, v in vals.items()):
                unchanged += 1
            elif session.set_data(doc, vals):
                updated += 1
            else:
                failed += 1
                self.state.failed += 1
            self.state.done += 1
            self._notify()
        session.invalidate()
        summary = f'{added} added, {updated} updated, {unchanged} already up to date'
        skipped = len([h for h in file_of if h not in found])
        if skipped:
            summary += f', {skipped} not in Arvest'
        if failed:
            summary += f', {failed} failed'
        self.set_step('Done', summary)


#: The editor's view, roughly (a laptop's browser, its side panels closed), to frame the documents in
VIEW_WIDTH, VIEW_HEIGHT, VIEW_MARGIN = 1280, 720, 60
#: After Arvest has the project, before the editor opens it
OPEN_DELAY = 2.0
SAVED_WAIT = 15.0


def _framing(items) -> dict:
    """The zoom and position that show every document at once when the editor opens the workspace
    (screen = world × zoom + translate), as the editor's own "show all" would."""
    if not items:
        return {}
    left = min(i['x'] for i in items)
    top = min(i['y'] for i in items)
    right = max(i['x'] + i['width'] for i in items)
    bottom = max(i['y'] + i['height'] for i in items)
    zoom = min((VIEW_WIDTH - 2 * VIEW_MARGIN) / max(right - left, 1), (VIEW_HEIGHT - 2 * VIEW_MARGIN) / max(bottom - top, 1), 1)
    return {'world_zoom': zoom,
            'world_translate_x': VIEW_WIDTH / 2 - (left + right) / 2 * zoom,
            'world_translate_y': VIEW_HEIGHT / 2 - (top + bottom) / 2 * zoom}


class ProjectTask(ArvestTask):
    """Makes an Arvest project of the selected images' documents, placed as Panoptic shows them, and opens it
    in Arvest's editor."""

    def __init__(self, plugin, instance_ids: list, plan: dict, title: str, folder: str, add_missing: bool):
        super().__init__(plugin, instance_ids, folder, add_missing)
        self.plan = plan
        self.title = title
        self.name = f'Arvest: open as a project, {plan["what"]}'

    def _run(self):
        from arvestapi.project import new_workspace, document_item
        got = self._documents()
        if got is None:
            return
        file_of, found, added, failed = got
        # one place per document (a document of several pages: its first image's)
        order, seen = [], set()
        for h in file_of:
            doc = found.get(h)
            if doc is not None and doc.id not in seen:
                seen.add(doc.id)
                order.append((h, doc))
        if self.plan['mode'] == 'map':
            order = [(h, d) for h, d in order if h in self.plan['positions']]
        if not order:
            self.set_step('Stopped', 'None of the selected images is in Arvest (tick Add missing to add them).')
            return
        self.set_step('Placing the documents', f'{len(order)} documents, {self.plan["what"]}')
        aspects = self.plugin.aspects_of({h for h, _ in order})
        ws = new_workspace('Main workspace')
        groups = []

        def item(doc, box):
            it = document_item(box['x'], box['y'], box['width'], box['height'], doc.get_full_url())
            it['fit_box'] = True
            ws['items'].append(it)
            return it['uuid']

        if self.plan['mode'] == 'map':
            boxes = arrange.as_in_view([self.plan['positions'][h] for h, _ in order],
                                       [aspects.get(h) for h, _ in order], grid=self.plan['grid'])
            for (h, doc), box in zip(order, boxes):
                item(doc, box)
        elif self.plan['mode'] == 'clusters':
            by = {}
            for h, doc in order:
                by.setdefault(self.plan['clusters'].get(h), []).append((h, doc))
            keys = sorted((k for k in by if k is not None), key=lambda k: [int(p) for p in str(k).split('.')])
            if None in by:
                keys.append(None)
            blocks = arrange.tile_groups([[aspects.get(h) for h, _ in by[k]] for k in keys])
            for n, (k, block) in enumerate(zip(keys, blocks)):
                uuids = [item(doc, box) for (h, doc), box in zip(by[k], block)]
                if k is not None:
                    groups.append({'name': f'Cluster {k}', 'colour': GROUP_COLOURS[n % len(GROUP_COLOURS)],
                                   'items': uuids, 'highlight': True})
        else:
            boxes = arrange.tile([aspects.get(h) for h, _ in order])
            uuids = [item(doc, box) for (h, doc), box in zip(order, boxes)]
            groups.append({'name': 'From Panoptic', 'colour': GROUP_COLOURS[0], 'items': uuids, 'highlight': True})
        ws['groups'] = groups
        ws.update(_framing(ws['items']))

        self.set_step('Making the project', self.title)
        content = {'name': self.title, 'description': 'Opened from Panoptic', 'authors': [], 'thumbnail_url': None,
                   'workspaces': [ws], 'current_workspace': 0, 'documents': None}
        project = self.plugin.session.client().create_project(title=self.title, description='Opened from Panoptic',
                                                              user_workspace=content)
        if project is None:
            raise ArvestError('Arvest did not make the project.')
        self.set_step('Opening the project', self.title)
        self._wait_until_saved(project.id, len(ws['items']))
        url = project.view_url()
        try:
            webbrowser.open(url)
        except Exception:
            pass
        summary = f'{len(order)} documents ({added} added to Arvest'
        summary += f', {failed} failed)' if failed else ')'
        self.set_step('Done', f'{summary}: {url}')

    def _wait_until_saved(self, project_id, items: int):
        """Until Arvest gives back the project as made (its documents, its own id: the second save), then a
        moment more: opened earlier, the editor showed it before it was all there, and did not zoom out."""
        client = self.plugin.session.client()
        deadline = time.time() + SAVED_WAIT
        while time.time() < deadline:
            try:
                p = client.get_project(project_id)
                content = (p.user_workspace or {}) if p else {}
                ws = (content.get('workspaces') or [{}])[0]
                if content.get('project_id') is not None and len(ws.get('items') or []) == items:
                    break
            except Exception:
                pass
            time.sleep(1)
        time.sleep(OPEN_DELAY)
