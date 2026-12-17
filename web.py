"""The plugin's own page, to connect to Arvest, browse your documents and add some to the project.

Panoptic gives plugins no page of their own, so each project's plugin serves one, on this
computer only (127.0.0.1, a free port), behind a secret in its address. Only requests that name
this address as their Host are answered (no other site can reach it through DNS tricks), and the
page's actions are JSON POSTs (no other site can send them from a form).
"""
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .arvest_session import ArvestError

PAGE = Path(__file__).parent / 'page.html'


class PageServer:
    def __init__(self, plugin):
        self.plugin = plugin
        self.secret = secrets.token_urlsafe(18)
        self.httpd = None
        self._lock = threading.Lock()

    @property
    def url(self) -> str:
        self.start()
        return f'http://127.0.0.1:{self.httpd.server_address[1]}/{self.secret}/'

    def start(self):
        with self._lock:
            if self.httpd is not None:
                return
            server = self

            class Handler(_Handler):
                page_server = server

            self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
            self.httpd.daemon_threads = True
            threading.Thread(target=self.httpd.serve_forever, daemon=True, name='arvest-page').start()

    def stop(self):
        with self._lock:
            if self.httpd is not None:
                self.httpd.shutdown()
                self.httpd.server_close()
                self.httpd = None


class _Handler(BaseHTTPRequestHandler):
    page_server: PageServer = None

    def log_message(self, *args):
        pass

    # ------------------------------------------------------------------ checks

    def _route(self):
        """The path after the secret, or None (and an answer sent) when the request is refused."""
        port = self.server.server_address[1]
        if self.headers.get('Host') not in (f'127.0.0.1:{port}', f'localhost:{port}'):
            self._send(403, b'Forbidden', 'text/plain')
            return None
        url = urlparse(self.path)
        parts = url.path.split('/', 2)
        if len(parts) < 2 or not secrets.compare_digest(parts[1], self.page_server.secret):
            self._send(404, b'Not found', 'text/plain')
            return None
        return (parts[2] if len(parts) > 2 else ''), parse_qs(url.query)

    def _send(self, status, body: bytes, mime: str, cache=False):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'private, max-age=86400' if cache else 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status, data):
        self._send(status, json.dumps(data).encode(), 'application/json')

    # ------------------------------------------------------------------ GET: the page, its images

    def do_GET(self):
        routed = self._route()
        if routed is None:
            return
        path, query = routed
        plugin = self.page_server.plugin
        try:
            if path == '':
                self._send(200, PAGE.read_bytes(), 'text/html; charset=utf-8')
            elif path == 'logo.svg':
                self._send(200, plugin.logo_svg(), 'image/svg+xml', cache=True)
            elif path == 'thumb':
                self._send(200, plugin.session.thumbnail(query.get('id', [''])[0]), 'image/jpeg', cache=True)
            else:
                self._send(404, b'Not found', 'text/plain')
        except ArvestError as e:
            self._send(404, str(e).encode(), 'text/plain')

    # ------------------------------------------------------------------ POST: what the page does

    def do_POST(self):
        routed = self._route()
        if routed is None:
            return
        path, _ = routed
        if (self.headers.get('Content-Type') or '').split(';')[0] != 'application/json':
            return self._send(415, b'JSON only', 'text/plain')
        try:
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
        except ValueError:
            return self._json(400, {'message': 'Bad request'})
        plugin = self.page_server.plugin
        calls = {
            'api/status': lambda: plugin.page_status(),
            'api/login': lambda: plugin.page_login(body.get('email'), body.get('password')),
            'api/logout': lambda: plugin.page_logout(),
            'api/browse': lambda: plugin.page_browse(body.get('folder') or ''),
            'api/import': lambda: plugin.page_import(body.get('ids') or []),
        }
        if path not in calls:
            return self._json(404, {'message': 'Not found'})
        try:
            self._json(200, calls[path]())
        except ArvestError as e:
            self._json(400, {'message': str(e)})
        except Exception as e:   # shown on the page rather than lost
            self._json(500, {'message': f'{type(e).__name__}: {e}'})
