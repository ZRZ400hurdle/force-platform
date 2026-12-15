"""HTTP boundary for the standalone commercial client."""
import hmac
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from .cross_inference import diagnose
from .demo_curves import demo
from .license_store import DEMO_KEY, GateError, LicenseStore
from .metrics import Trial

ROOT = Path(__file__).resolve().parents[1]
ASSETS = {
    "/": ("client/index.html", "text/html; charset=utf-8"),
    "/index.html": ("client/index.html", "text/html; charset=utf-8"),
    "/quick.js": ("client/quick.js", "text/javascript; charset=utf-8"),
    "/quick.css": ("client/quick.css", "text/css; charset=utf-8"),
    "/coach.ico": ("frontend/coach.ico", "image/x-icon"),
}


class Gateway:
    def __init__(self, path):
        self.demo_enabled = os.getenv("FP_DEMO", "1") == "1"
        self.store = LicenseStore(path, demo=self.demo_enabled)
        self.admin = os.getenv("FP_ADMIN_TOKEN")
        self.origin = os.getenv("FP_ORIGIN", "").rstrip("/")

    def check_origin(self, handler):
        if self.origin == "*":  # public cloud demo behind a platform proxy (e.g. ModelScope Studio)
            return
        origin = handler.headers.get("Origin")
        host = handler.headers.get("Host", "")
        port = handler.server.server_port
        allowed = {f"localhost:{port}", f"127.0.0.1:{port}"}
        if self.origin:
            allowed.add(urlsplit(self.origin).netloc)
        if host not in allowed or (origin and origin not in ("http://"+host, "https://"+host)):
            raise GateError(403, "Forbidden", "只接受本站请求。")

    def key(self, handler):
        headers = handler.headers
        key = headers.get("X-License-Key", headers.get("LicenseKey", DEMO_KEY))
        if not self.demo_enabled and key.strip() == DEMO_KEY:
            raise GateError(401, "Unauthorized", "请输入正式授权码。")
        return key

    def get(self, handler, path, commercial):
        if path in ("/api/v1/license", "/api/v1/biomech/quota"):
            quota = self.store.status(self.key(handler))
            self.store.require(quota)
            handler._send_json(quota)
        elif path.startswith("/api/v1/biomech/demos/"):
            handler._send_json(demo(path.rsplit("/",1)[-1]))
        elif commercial:
            if path not in ASSETS:
                raise GateError(404, "Not Found", "未开放此资源。")
            asset, mime = ASSETS[path]
            handler._send_bytes((ROOT / asset).read_bytes(), mime)
        else:
            return False
        return True

    def post(self, handler, path, body, service):
        if path == "/api/v1/admin/licenses":
            token = handler.headers.get("Authorization","")
            if not self.admin or not hmac.compare_digest(token.encode(), ("Bearer "+self.admin).encode()):
                raise GateError(403, "Forbidden", "需要后台授权。")
            handler._send_json(self.store.manage(body))
        elif path == "/api/v1/biomech/prepare":
            handler._send_json(Trial(body).public())
        elif path in ("/api/v1/biomech/diagnose", "/api/v1/diagnose"):
            def compute():
                if service and path=="/api/v1/diagnose" and "records" not in body and "slot" not in body:
                    result = service.run_stateless_diagnose(body)
                else:
                    result = diagnose(body)
                json.dumps(result, allow_nan=False)
                return result
            handler._send_json(self.store.diagnose(self.key(handler), compute))
        elif service is None:
            raise GateError(404, "Not Found", "未开放此接口。")
        else:
            return False
        return True
