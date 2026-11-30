"""
Serwer dla OBS (Źródło przeglądarki / Browser Source).

  http://localhost:PORT/              - lista adresów
  http://localhost:PORT/stream        - wszystkie włączone overlaye w jednym źródle (pozycje jak na ekranie)
  http://localhost:PORT/overlay/KEY   - pojedynczy overlay (standings, relative, inputs, radar, clock)

Klatki to PNG z przezroczystością, wysyłane tylko gdy pojawi się nowa (long-polling),
więc Inputs i Radar idą płynnie, a Standings nie obciąża komputera.
"""
from __future__ import annotations

import io
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

PAGE_STYLE = "html,body{margin:0;padding:0;background:transparent;overflow:hidden}img{display:block}"

POLL_JS = r"""
function follow(img, key){
  let last=-1, url=null;
  async function loop(){
    try{
      const r=await fetch('/frame/'+key+'?since='+last,{cache:'no-store'});
      if(r.status===200){
        last=+r.headers.get('X-Frame');
        const b=await r.blob(); const u=URL.createObjectURL(b);
        await new Promise(res=>{const n=new Image(); n.onload=()=>{img.src=u; if(url) URL.revokeObjectURL(url); url=u; res();}; n.onerror=res; n.src=u;});
      } else if(r.status===404){ img.removeAttribute('src'); await new Promise(z=>setTimeout(z,1000)); }
    }catch(e){ await new Promise(z=>setTimeout(z,1000)); }
    setTimeout(loop,0);
  }
  loop();
}
"""

SINGLE_HTML = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>{title}</title>
<style>{style}</style></head><body><img id="i"><script>{js}follow(document.getElementById('i'),'{key}');</script>
</body></html>"""

STREAM_HTML = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>iRacing Overlay - stream</title>
<style>{style} #c{{position:relative}} #c img{{position:absolute}}</style></head><body><div id="c"></div>
<script>{js}
const c=document.getElementById('c'); const imgs={{}};
async function layout(){{
  try{{
    const L=await (await fetch('/layout.json',{{cache:'no-store'}})).json();
    c.style.width=L.screen[0]+'px'; c.style.height=L.screen[1]+'px';
    for(const o of L.overlays){{
      let im=imgs[o.key];
      if(!im){{ im=document.createElement('img'); c.appendChild(im); imgs[o.key]=im; follow(im,o.key); }}
      im.style.left=(o.x-L.origin[0])+'px'; im.style.top=(o.y-L.origin[1])+'px';
      im.style.display=o.visible?'block':'none';
    }}
  }}catch(e){{}}
  setTimeout(layout,1000);
}}
layout();
</script></body></html>"""


class ObsServer:
    def __init__(self, get_overlays, get_screen, port=8186, lan=False):
        self.get_overlays = get_overlays     # () -> lista overlayów
        self.get_screen = get_screen         # () -> (szerokość, wysokość) ekranu
        self.port = port
        self.lan = lan
        self.httpd = None
        self.last_request = 0.0
        self._png = {}                       # key -> (frame_id, bytes)
        self._png_lock = threading.Lock()
        self.error = None

    # ---------------------------------------------------------------- start/stop
    def start(self):
        self.stop()
        host = "0.0.0.0" if self.lan else "127.0.0.1"
        for p in range(self.port, self.port + 10):
            try:
                self.httpd = ThreadingHTTPServer((host, p), self._handler())
                self.httpd.daemon_threads = True
                self.port = p
                break
            except OSError as e:
                self.error = str(e)
                self.httpd = None
        if self.httpd:
            self.error = None
            threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self.httpd is not None

    def stop(self):
        if self.httpd:
            try:
                self.httpd.shutdown()
                self.httpd.server_close()
            except Exception:
                pass
        self.httpd = None

    @property
    def running(self):
        return self.httpd is not None

    def active(self) -> bool:
        """Czy OBS (albo przeglądarka) pobiera teraz klatki."""
        return self.running and time.time() - self.last_request < 3.0

    def url(self, path=""):
        return f"http://localhost:{self.port}/{path}"

    # -------------------------------------------------------------------- dane
    def _find(self, key):
        for ov in self.get_overlays():
            if ov.key == key:
                return ov
        return None

    def _frame_png(self, ov):
        with ov.lock:
            img, fid = ov.frame, ov.frame_id
        if img is None:
            return fid, None
        with self._png_lock:
            cached = self._png.get(ov.key)
            if cached and cached[0] == fid:
                return cached
        buf = io.BytesIO()
        img.save(buf, "PNG", compress_level=1)
        data = (fid, buf.getvalue())
        with self._png_lock:
            self._png[ov.key] = data
        return data

    def _layout(self):
        ovs = self.get_overlays()
        sw, sh = self.get_screen()
        return {
            "screen": [sw, sh], "origin": [0, 0],
            "overlays": [{"key": o.key, "x": int(o.ocfg["x"]), "y": int(o.ocfg["y"]),
                          "visible": bool(o.ocfg["visible"])} for o in ovs],
        }

    def _index(self):
        ovs = self.get_overlays()
        sw, sh = self.get_screen()
        rows = "".join(f'<li><a href="/overlay/{o.key}">{o.title.title()}</a> - '
                       f'<code>{self.url("overlay/" + o.key)}</code></li>' for o in ovs)
        return (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>iRacing Overlay - OBS</title>"
                f"<style>body{{font-family:Segoe UI,sans-serif;background:#111;color:#eee;padding:24px}}"
                f"a{{color:#ff4b45}}code{{color:#aaa}}</style></head><body><h2>iRacing Overlay - OBS</h2>"
                f"<p>Wszystkie overlaye w jednym źródle ({sw}×{sh}): <a href='/stream'>/stream</a></p>"
                f"<ul>{rows}</ul></body></html>")

    # ----------------------------------------------------------------- handler
    def _handler(self):
        srv = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _send(self, code, body=b"", ctype="text/html; charset=utf-8", headers=None):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Access-Control-Allow-Origin", "*")
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                if body:
                    self.wfile.write(body)

            def do_GET(self):
                u = urlparse(self.path)
                path = u.path.rstrip("/") or "/"
                try:
                    if path == "/":
                        self._send(200, srv._index().encode())
                    elif path == "/stream":
                        srv.last_request = time.time()
                        self._send(200, STREAM_HTML.format(style=PAGE_STYLE, js=POLL_JS).encode())
                    elif path.startswith("/overlay/"):
                        key = path.split("/")[-1]
                        ov = srv._find(key)
                        if not ov:
                            return self._send(404, b"nie ma takiego overlaya")
                        srv.last_request = time.time()
                        self._send(200, SINGLE_HTML.format(title=ov.title, style=PAGE_STYLE, js=POLL_JS,
                                                           key=key).encode())
                    elif path == "/layout.json":
                        self._send(200, json.dumps(srv._layout()).encode(), "application/json")
                    elif path.startswith("/frame/"):
                        key = path.split("/")[-1]
                        ov = srv._find(key)
                        if not ov or not ov.ocfg["visible"]:
                            return self._send(404, b"")
                        srv.last_request = time.time()
                        since = int((parse_qs(u.query).get("since") or ["-1"])[0])
                        deadline = time.time() + 0.25
                        while ov.frame_id == since and time.time() < deadline:
                            time.sleep(0.004)  # czekaj na nową klatkę (long-poll)
                        fid, png = srv._frame_png(ov)
                        if png is None or fid == since:
                            return self._send(204)
                        self._send(200, png, "image/png", {"X-Frame": str(fid),
                                                           "Access-Control-Expose-Headers": "X-Frame"})
                    else:
                        self._send(404, b"")
                except (BrokenPipeError, ConnectionResetError):
                    pass

        return H
