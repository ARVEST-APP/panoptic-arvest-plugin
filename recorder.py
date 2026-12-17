"""What Panoptic computed for the browser, kept to send it to Arvest without computing it again.

Panoptic runs a semantic search (search bar) and a clustering (a group's Cluster button) as calls to plugin
functions (hooks 'text_search' and 'group', PanopticML's for instance) through the project's action
registry, and keeps the results in the browser only: neither is saved. This module watches the registry's
calls and keeps those results:

- searches: the scores, per search (sha1 -> score). A search over part of the images (Panoptic searches
  again only what changed) adds to what was kept for that same search.
- clusters: each image's cluster, as Panoptic shows it: "Cluster 3" gives 3. Clustering a cluster again
  divides it: its images get "3.0", "3.1"…, as Panoptic's "Save the clusters" names them.

Both are lost when Panoptic restarts, as Panoptic's own clusters and scores are.
"""
import re
import threading
import time

KEEP = 8   # searches kept per project
NUMBER = re.compile(r'(\d+)\s*$')


class SearchMemory:
    def __init__(self):
        self._lock = threading.Lock()
        self.searches: dict = {}   # (function id, text, vector type id) -> {'text', 'scores', 'at'}

    def record(self, function_id: str, ctx, result):
        text = (ctx.ui_inputs or {}).get('text')
        groups = getattr(result, 'groups', None) or []
        if not text or not groups:
            return
        group = groups[0]
        values = group.scores.values if group.scores else None
        if not values:
            return
        vec = (ctx.ui_inputs or {}).get('vec_type')
        vec_id = vec.get('id') if isinstance(vec, dict) else getattr(vec, 'id', vec)
        key = (function_id, text, vec_id)
        with self._lock:
            entry = self.searches.setdefault(key, {'text': text, 'scores': {}})
            entry['scores'].update({s: float(v) for s, v in zip(group.sha1s or [], values)})
            entry['at'] = time.time()
            for old in sorted(self.searches, key=lambda k: self.searches[k]['at'])[:-KEEP]:
                del self.searches[old]

    def latest(self):
        with self._lock:
            if not self.searches:
                return None
            entry = max(self.searches.values(), key=lambda e: e['at'])
            return {'text': entry['text'], 'scores': dict(entry['scores'])}


class ClusterMemory:
    def __init__(self, sha1_of):
        self._lock = threading.Lock()
        self._sha1_of = sha1_of      # instance ids -> {id: sha1}
        self.cluster: dict = {}      # instance id -> '3' or '3.1'

    def record(self, ctx, result):
        groups = getattr(result, 'groups', None) or []
        target = list(ctx.instance_ids or [])
        if not groups or not target:
            return
        sha1_of = self._sha1_of(target)
        by_sha1: dict = {}
        for iid in target:
            by_sha1.setdefault(sha1_of.get(iid), []).append(iid)
        assigned = {}
        for i, group in enumerate(groups):
            m = NUMBER.search(group.name or '')
            number = m.group(1) if m else str(i)
            for iid in group.ids or []:
                assigned[iid] = number
            for sha1 in group.sha1s or []:
                for iid in by_sha1.get(sha1, []):
                    assigned.setdefault(iid, number)
        with self._lock:
            prefix = self._divided_cluster(set(target))
            for iid in target:   # what was there is replaced, as on Panoptic's screen
                self.cluster.pop(iid, None)
            for iid, number in assigned.items():
                self.cluster[iid] = f'{prefix}.{number}' if prefix else number

    def _divided_cluster(self, target: set) -> str:
        """The cluster these images are exactly (they are being divided into sub-clusters), or ''."""
        values = [self.cluster.get(i) for i in target]
        if not values or any(v is None for v in values):
            return ''
        common = []
        for level in zip(*[v.split('.') for v in values]):
            if len(set(level)) != 1:
                break
            common.append(level[0])
        while common:
            prefix = '.'.join(common)
            members = {i for i, v in self.cluster.items() if v == prefix or v.startswith(prefix + '.')}
            if members == target:
                return prefix
            common.pop()
        return ''

    def values(self, instance_ids):
        """instance id -> cluster number (an int, or '3.1' for a sub-cluster)."""
        with self._lock:
            out = {}
            for iid in instance_ids:
                v = self.cluster.get(iid)
                if v is not None:
                    out[iid] = int(v) if v.isdigit() else v
            return out


class Recorder:
    def __init__(self, sha1_of):
        self.searches = SearchMemory()
        self.clusters = ClusterMemory(sha1_of)


def watch(registry, sha1_of) -> Recorder:
    """Starts keeping the searches and clusterings called through this registry (once per registry: a
    reloaded plugin gets the same recorder back)."""
    recorder = getattr(registry, '_arvest_recorder', None)
    if recorder is not None:
        recorder.clusters._sha1_of = sha1_of
        return recorder
    recorder = Recorder(sha1_of)
    original = registry.call

    def call(function_id, ctx):
        result = original(function_id, ctx)
        try:
            action = registry.actions.get(function_id)
            hooks = (action.description.hooks or []) if action is not None else []
            if 'text_search' in hooks:
                recorder.searches.record(function_id, ctx, result)
            elif 'group' in hooks:
                recorder.clusters.record(ctx, result)
        except Exception as e:   # never let the keeping break Panoptic's own call
            print(f'Arvest: keeping a result failed: {e}')
        return result

    registry.call = call
    registry._arvest_recorder = recorder
    return recorder
