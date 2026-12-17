"""The connection to Arvest, shared by every Panoptic project of this Panoptic.

Only the access token Arvest gives at login is kept (never the password), in
<Panoptic's folder>/plugin_data/arvest/session.json, readable by this user only. What is
read from the documents (their kind, their pages' images) is kept next to it, per document
version, so each manifest is read once.
"""
from __future__ import annotations

import io
import json
import os
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import arvestapi
from arvestapi import iiif
from arvestapi.connection import TIMEOUT, servers, session as http

SERVER = 'live'
ADDRESSES = servers(SERVER)

#: Manifests read at a time (they are on Arvest's file server or a library's)
READERS = 6
#: Seconds the document list is reused before asking Arvest again
LIST_TTL = 60
THUMB_SIZE = 256
#: Key kept in the metadata of a document Panoptic added to Arvest: its image's sha1
SHA1_MARK = 'panoptic_sha1'


class ArvestError(Exception):
    """A message for the user."""


def _home() -> Path:
    db = Path(os.environ.get('PANOPTIC_DB') or '~/.panoptic/panoptic.db').expanduser()
    base = db.parent if db.suffix == '.db' else db
    path = base / 'plugin_data' / 'arvest'
    path.mkdir(parents=True, exist_ok=True)
    return path


class ArvestSession:
    def __init__(self):
        self.home = _home()
        self._lock = threading.RLock()
        self._client = None
        self._docs = None
        self._all = []
        self._docs_at = 0.0
        self._info = self._load_json('documents.json')  # 'id:updated_at' -> {kind, pages, thumb}
        self.expired = False

    # ------------------------------------------------------------------ files

    def _load_json(self, name):
        try:
            return json.loads((self.home / name).read_text())
        except (OSError, ValueError):
            return {}

    def _save_json(self, name, data, private=False):
        path = self.home / name
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(data))
        if private:
            os.chmod(tmp, 0o600)
        tmp.replace(path)

    # ------------------------------------------------------------------ account

    @property
    def saved(self) -> dict:
        return self._load_json('session.json')

    def status(self) -> dict:
        s = self.saved
        connected = bool(s.get('token'))
        message = None
        if not connected and self.expired:
            message = 'Your Arvest session has expired: connect again.'
        return {
            'connected': connected,
            'account': s.get('name') or s.get('email'),
            'server': urlparse(ADDRESSES['api']).hostname,
            'message': message or (None if connected else 'Connect with your Arvest account (arvest.app).'),
            'login_fields': [
                {'name': 'email', 'label': 'Email', 'type': 'email'},
                {'name': 'password', 'label': 'Password', 'type': 'password'},
            ],
        }

    def login(self, email: str, password: str) -> dict:
        email, password = (email or '').strip(), password or ''
        if not email or not password:
            raise ArvestError('Give your Arvest email and password.')
        with self._lock:
            try:
                ar = arvestapi.Arvest(email, password, server=SERVER)
            except Exception as e:
                raise ArvestError(f'Arvest could not be reached: {e}')
            if not ar.connected:
                raise ArvestError('Arvest did not accept this email and password '
                                  '(and an account must have confirmed its email).')
            self._save_json('session.json', {'token': ar.access_token, 'email': email,
                                             'name': ar.profile.name if ar.profile else email}, private=True)
            self._client, self._docs, self.expired = ar, None, False
        return self.status()

    def logout(self) -> dict:
        with self._lock:
            try:
                (self.home / 'session.json').unlink()
            except FileNotFoundError:
                pass
            self._client, self._docs, self.expired = None, None, False
        return self.status()

    def _expire(self):
        self.logout()
        self.expired = True
        raise ArvestError('Your Arvest session has expired: connect again.')

    def client(self):
        with self._lock:
            if self._client is not None:
                return self._client
            token = self.saved.get('token')
            if not token:
                raise ArvestError('Not connected to Arvest.')
            try:
                ar = arvestapi.Arvest(access_token=token, server=SERVER)
            except Exception as e:
                raise ArvestError(f'Arvest could not be reached: {e}')
            if not ar.connected:
                self._expire()
            self._client = ar
            return ar

    # ------------------------------------------------------------------ documents

    def documents(self, refresh=False) -> list:
        """The account's photo documents: [(Manifest, info)], info = {kind, pages, thumb}."""
        with self._lock:
            if self._docs is not None and not refresh and time.time() - self._docs_at < LIST_TTL:
                return self._docs
            ar = self.client()
            docs = ar.get_documents()
            if docs is None:
                # a list refused: an expired token, else Arvest is unwell
                if ar._get_profile() is None:
                    self._expire()
                raise ArvestError('Arvest did not give the list of documents: try again in a moment.')
            infos = self._read_infos(docs)
            self._all = docs
            self._docs = [(d, infos[_key(d)]) for d in docs if infos[_key(d)]['kind'] == 'image']
            self._docs_at = time.time()
            return self._docs

    def _read_infos(self, docs) -> dict:
        from concurrent.futures import ThreadPoolExecutor
        todo = [d for d in docs if _key(d) not in self._info]

        def read(d):
            content = d.get_content()
            if content is None:
                return _key(d), None   # unreadable now: asked again next time
            pages = [p.get('id') for p in iiif.painted_all(content)]
            return _key(d), {
                'kind': iiif.kind_of(content),
                'pages': [p for p in pages if p],
                'thumb': d.thumbnail_url or iiif.thumbnail_of(content)
                         or iiif.thumbnail_of((iiif.pages(content) or [{}])[0]),
            }

        if todo:
            with ThreadPoolExecutor(max_workers=READERS) as pool:
                for key, info in pool.map(read, todo):
                    if info is not None:
                        self._info[key] = info
            self._save_json('documents.json', self._info)
        return {_key(d): self._info.get(_key(d), {'kind': 'unknown', 'pages': []}) for d in docs}

    def all_documents(self, refresh=False) -> list:
        """Every document of the account (Manifests), photos or not."""
        with self._lock:
            self.documents(refresh)
            return list(self._all)

    def invalidate(self):
        with self._lock:
            self._docs = None

    def add_document(self, source: str, title: str, folder: str, sha1: str):
        """Adds a file (or an image's address) as a new document, marked with its sha1. None on failure."""
        ar = self.client()
        try:
            return ar.add_document(source, title=title, folder=folder or None, mark={SHA1_MARK: sha1})
        finally:
            self.invalidate()

    def set_data(self, doc, values: dict) -> bool:
        """Merges values into a document's data (Arvest's Data tab)."""
        self.client()
        return bool(doc.set_data(values))

    def document(self, doc_id: str):
        for d, info in self.documents():
            if str(d.id) == str(doc_id):
                return d, info
        raise ArvestError(f'Document {doc_id} is not among your Arvest photo documents.')

    # ------------------------------------------------------------------ files

    def fetch(self, url: str) -> bytes:
        """A file's bytes. The token goes only to Arvest's own API, never to other servers."""
        headers = {}
        if urlparse(url).netloc == urlparse(ADDRESSES['api']).netloc and self.saved.get('token'):
            headers['Authorization'] = f"Bearer {self.saved['token']}"
        r = http.get(url, headers=headers, timeout=TIMEOUT)
        if r.status_code != 200:
            raise ArvestError(f'{url} answered {r.status_code}')
        return r.content

    def thumbnail(self, doc_id: str) -> bytes:
        d, info = self.document(doc_id)
        path = self.home / 'thumbs' / f'{_key(d).replace(":", "_")}.jpg'
        if path.exists():
            return path.read_bytes()
        url = info.get('thumb') or (info['pages'][0] if info['pages'] else None)
        if not url:
            raise ArvestError('This document has no image.')
        from PIL import Image
        with Image.open(io.BytesIO(self.fetch(url))) as img:
            img = img.convert('RGB')
            img.thumbnail((THUMB_SIZE, THUMB_SIZE))
            buf = io.BytesIO()
            img.save(buf, format='jpeg', quality=85)
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(buf.getvalue())
        return buf.getvalue()


def _key(d) -> str:
    return f'{d.id}:{d.updated_at}'


_session: ArvestSession | None = None
_session_lock = threading.Lock()


def get_session() -> ArvestSession:
    global _session
    with _session_lock:
        if _session is None:
            _session = ArvestSession()
        return _session
