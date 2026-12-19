"""Loopback-only JSON API and static web interface. Run with py -3.14 -B server.py."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
from urllib.parse import urlsplit

from harness import Denied, Settings
from web_tasks import Problem, TaskQueue, bad_request, check_path

STATIC = Path(__file__).resolve().parent / "web"
ASSETS = {"/": ("index.html","text/html"), "/app.js": ("app.js","text/javascript"),
          "/app.css": ("app.css","text/css"), "/folder.svg": ("folder.svg","image/svg+xml"),
          "/mark.svg": ("mark.svg","image/svg+xml")}
TASK_PATH = re.compile(r"/api/tasks/([0-9a-f]{32})(?:/(approve|reject))?")
ERRORS = {
    "INVALID_ROOT": (400, "找不到可用的文件夹。请检查本机完整路径，不能选择整个盘符。"),
    "INVALID_TRACE_DIR": (400, "请选择与日志目录分开的文件夹。"),
    "TRACE_UNAVAILABLE": (500, "暂时无法记录账本，请检查日志目录。"),
    "SOURCE_CHANGED": (409, "源文件已改名、移走或发生变化。请拒绝旧计划，重新生成计划。"),
    "CONFLICT": (409, "同一目标只能保留一个原名，请检查重名选择。"),
    "NOT_FOUND": (409, "找不到原文件，请检查文件夹后重新生成计划。"),
    "IO_ERROR": (500, "暂时无法读取文件，请检查访问权限和文件占用情况后重试。"),
    "STALE_PLAN": (409, "计划已更新，请查看新计划。"),
    "UNSAFE_PATH": (409, "路径未通过安全检查，操作已停止。"),
}


def unique_keys(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise bad_request()
    return obj


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Never echo URLs, request bodies or filenames to the server console.

    def send_error(self, code, message=None, explain=None):
        # BaseHTTPRequestHandler normally emits HTML and echoes the request line.
        self.close_connection = True
        if code == 501:
            return self._reply(405, dict(code="METHOD_NOT_ALLOWED", message="不支持此请求方式。"))
        self._reply(code, dict(code="BAD_REQUEST", message="请求格式有误。"))

    def _reply(self, status, payload, content_type="application/json"):
        if not isinstance(payload, bytes):
            payload = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; base-uri 'none'; "
                         "frame-ancestors 'none'; object-src 'none'; form-action 'none'")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    def _local(self):
        port = self.server.server_port
        host = self.headers.get("Host")
        # A link may open the homepage. No cross-site fetch, frame or API is allowed.
        open_home = (self.command == "GET" and self.path == "/" and
                     self.headers.get("Sec-Fetch-Mode") == "navigate" and
                     self.headers.get("Sec-Fetch-Dest") == "document")
        if (len(self.headers.get_all("Host", [])) != 1 or
                host not in {f"127.0.0.1:{port}",f"localhost:{port}"} or
                self.headers.get("Origin", "http://" + host) != "http://" + host or
                (not open_home and self.headers.get("Sec-Fetch-Site") in {"cross-site", "same-site"})):
            raise Problem(403, "LOCAL_ONLY", "请通过本机服务页面操作。")
        if "?" in self.path or "#" in self.path or urlsplit(self.path).netloc:
            raise bad_request()

    def _body(self):
        if self.headers.get_content_type() != "application/json":
            raise Problem(415, "JSON_REQUIRED", "请使用 JSON 请求体。")
        if self.headers.get("Transfer-Encoding") or len(self.headers.get_all("Content-Length", [])) != 1:
            raise bad_request()
        size = int(self.headers["Content-Length"])
        if size < 0 or size > 1024 * 1024:
            raise Problem(413, "BODY_SIZE", "请求内容过长。")
        body = json.loads(self.rfile.read(size).decode("utf-8"), object_pairs_hook=unique_keys)
        if type(body) is not dict:
            raise bad_request()
        return body

    def _route(self):
        self._local()
        jobs = self.server.jobs
        if self.command == "GET" and self.path in ASSETS:
            name, mime = ASSETS[self.path]
            data = (STATIC / name).read_bytes()
            if name == "index.html":
                data = data.replace(b"__TASK_IDS__", ",".join(jobs.ids()).encode("ascii"))
            return self._reply(200, data, mime)
        match = TASK_PATH.fullmatch(self.path)
        if self.command == "GET" and match and not match[2]:
            return self._reply(200, jobs.read(match[1]))
        if self.command == "POST" and self.path == "/api/tasks":
            body = self._body()
            if body.keys() == {"folder", "check_only"} and body["check_only"] is True:
                check_path(body["folder"], jobs.settings.trace_dir)
                return self._reply(200, {"valid":True})
            if body.keys() == {"folder", "request"}:
                return self._reply(202, jobs.submit(body["folder"],body["request"]))
            if body.keys() == {"task_id", "plan_id", "choices"} and type(body["task_id"]) is str:
                job = jobs.lookup(body["task_id"])
                return self._reply(200, job.decide("revise",body["plan_id"],body["choices"]))
            raise bad_request()
        if self.command == "POST" and match and match[2]:
            body = self._body()
            if body.keys() != {"plan_id"}:
                raise bad_request()
            data = jobs.lookup(match[1]).decide(match[2],body["plan_id"])
            return self._reply(202 if match[2] == "approve" else 200, data)
        if match or self.path == "/api/tasks" or self.command not in {"GET","POST"}:
            raise Problem(405, "METHOD_NOT_ALLOWED", "不支持此请求方式。")
        raise Problem(404, "NOT_FOUND", "找不到请求的页面。")

    def _handle(self):
        try:
            self.connection.settimeout(15)
            self._route()
        except Problem as exc:
            self._reply(exc.status, dict(code=exc.code, message=exc.message))
        except Denied as exc:
            status, message = ERRORS.get(str(exc), (409, "当前操作已被阻止，请查看任务状态。"))
            self._reply(status, dict(code=str(exc), message=message))
        except (ValueError, RecursionError):
            self._reply(400, dict(code="BAD_REQUEST",message="请求格式有误。"))
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except Exception:
            self._reply(500, dict(code="SERVER_ERROR",message="服务处理失败，请稍后重试。"))

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_HEAD = _handle


class LocalServer(ThreadingHTTPServer):
    def server_close(self):
        super().server_close()
        if hasattr(self, "jobs"):
            self.jobs.close()


def make_server(settings, *, port=8766, client_factory=None):
    server = LocalServer(("127.0.0.1", port), Handler)
    server.jobs = TaskQueue(settings, client_factory)
    return server


if __name__ == "__main__":
    with make_server(Settings.load()) as server:
        print(f"文件整理工作台  http://127.0.0.1:{server.server_port}/   Ctrl+C 停止", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
