import json
import os
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "127.0.0.1"
PORT = 8080
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ALLOWED_TARGET_HOST = "https://backend.naaloo.com"


class LocalNaalooBridge(BaseHTTPRequestHandler):
    def _send_json(self, status_code: int, payload: object):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            index_path = os.path.join(BASE_DIR, "index.html")
            if not os.path.exists(index_path):
                self._send_json(404, {"error": "Falta index.html en la misma carpeta que server.py"})
                return
            with open(index_path, "rb") as f:
                content = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
            return

        if parsed.path == "/health":
            self._send_json(200, {"status": "ok", "engine": "python-local"})
            return

        self._send_json(404, {"error": "Ruta no encontrada"})

    def do_POST(self):
        if self.path != "/api/proxy":
            self._send_json(404, {"error": "Endpoint no válido"})
            return

        try:
            content_length = int(self.headers.get("Content-Length", "0"))
            raw_body = self.rfile.read(content_length)
            req_data = json.loads(raw_body.decode("utf-8"))
        except Exception as exc:
            self._send_json(400, {"error": f"JSON inválido hacia el motor Python: {exc}"})
            return

        base_url = str(req_data.get("baseUrl", ALLOWED_TARGET_HOST)).strip().rstrip("/")
        if not base_url.startswith("https://"):
            self._send_json(400, {"error": "La URL base debe comenzar con https://"})
            return

        path = str(req_data.get("path", "/personal/")).strip()
        if not path.startswith("/"):
            path = "/" + path

        method = str(req_data.get("method", "GET")).upper()
        if method not in ("GET", "POST", "PUT", "DELETE"):
            self._send_json(400, {"error": f"Método HTTP no permitido: {method}"})
            return

        params = req_data.get("params") or {}
        clean_params = {
            k: str(v).strip()
            for k, v in params.items()
            if v is not None and str(v).strip() != ""
        }
        query_string = urllib.parse.urlencode(clean_params)
        target_url = f"{base_url}{path}" + (f"?{query_string}" if query_string else "")

        token = str(req_data.get("token", "")).strip()
        if not token:
            self._send_json(400, {"error": "Falta el token JWT"})
            return

        auth_value = token if token.lower().startswith("bearer ") else f"Bearer {token}"
        headers = {
            "Authorization": auth_value,
            "Accept": "application/json",
            "User-Agent": "NaalooLocalConsole/1.0",
        }

        company_id = str(req_data.get("companyId", "")).strip()
        if company_id:
            headers["X-Company-Id"] = company_id
            headers["X-Tenant-Id"] = company_id

        payload_body = req_data.get("body", None)
        encoded_body = None
        if payload_body is not None and method in ("POST", "PUT"):
            headers["Content-Type"] = "application/json"
            encoded_body = (
                payload_body.encode("utf-8")
                if isinstance(payload_body, str)
                else json.dumps(payload_body).encode("utf-8")
            )

        http_req = urllib.request.Request(
            url=target_url,
            data=encoded_body,
            headers=headers,
            method=method,
        )

        try:
            with urllib.request.urlopen(http_req, timeout=25) as resp:
                resp_text = resp.read().decode("utf-8", errors="replace")
                status = resp.status
        except urllib.error.HTTPError as http_err:
            err_text = http_err.read().decode("utf-8", errors="replace")
            self._send_json(
                200,
                {
                    "ok": False,
                    "status": http_err.code,
                    "url": target_url,
                    "error": err_text[:1000] or str(http_err),
                },
            )
            return
        except Exception as net_err:
            self._send_json(
                200,
                {
                    "ok": False,
                    "status": 0,
                    "url": target_url,
                    "error": f"Error de conexión desde Python: {net_err}",
                },
            )
            return

        try:
            parsed_resp = json.loads(resp_text) if resp_text else {}
        except json.JSONDecodeError:
            parsed_resp = resp_text

        self._send_json(
            200,
            {
                "ok": True,
                "status": status,
                "url": target_url,
                "data": parsed_resp,
            },
        )

    def log_message(self, format, *args):
        return


if __name__ == "__main__":
    server = ThreadingHTTPServer((HOST, PORT), LocalNaalooBridge)
    print(f"Motor Python activo en http://{HOST}:{PORT} (Ctrl+C para detener)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor detenido.")
