"""Máy chủ GitHub giả lập (HTTP thật trên localhost) để kiểm thử mã gọi API mà không cần mạng/token.

LƯU Ý: đây là hiểu biết của chúng tôi về GitHub REST API, KHÔNG phải GitHub thật. Test dùng nó chứng
minh logic của repo-guard đúng với hành vi đã mô tả; vẫn phải kiểm thử trên GitHub thật (Giai đoạn 6).
"""
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BOT = {"login": "github-actions[bot]", "type": "Bot"}


class FakeGitHub:
    def __init__(self, token="test-token", repo="org/repo", page_cap=100):  # repo-guard: allow-secret (token giả cho test)
        self.token, self.repo, self.page_cap = token, repo, page_cap
        self.comments: dict[int, list[dict]] = {}
        self.statuses: list[dict] = []
        self.requests: list[tuple[str, str]] = []
        self.queries: list[tuple[str, str]] = []     # (đường dẫn, chuỗi truy vấn) để kiểm tra tham số gửi lên
        self.repos: dict[str, dict] = {}        # 'org/g01' -> {'commits': [...], 'pulls': [...], 'pull_commits': {n: [...]}}
        self.repo_fail: dict[str, tuple[int, str]] = {}   # repo -> (status, message)
        self.fail: dict[str, tuple[int, str]] = {}   # "create_comment" -> (403, "Resource not accessible...")
        self._next_id = 1000
        self._lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):  # im lặng
                pass

            def _send(self, code, payload=None, headers=None):
                raw = b"" if payload is None else json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(raw)

            def _handle(self, method):
                with outer._lock:
                    path, _, query = self.path.partition("?")
                    outer.requests.append((method, path))
                    outer.queries.append((path, query))
                    if self.headers.get("Authorization") != f"Bearer {outer.token}":
                        return self._send(401, {"message": "Bad credentials"})
                    length = int(self.headers.get("Content-Length") or 0)
                    body = json.loads(self.rfile.read(length) or b"{}") if length else {}
                    r = re.escape(outer.repo)
                    m = re.fullmatch(rf"/repos/{r}/issues/(\d+)/comments", path)
                    if m and method == "GET":
                        n = int(m.group(1))
                        q = dict(p.split("=") for p in query.split("&") if p)
                        per = min(int(q.get("per_page", 30)), outer.page_cap)
                        page = int(q.get("page", 1))
                        items = outer.comments.get(n, [])
                        chunk = items[(page - 1) * per: page * per]
                        link = {}
                        if page * per < len(items):
                            link["Link"] = f'<http://x/?page={page + 1}>; rel="next"'
                        return self._send(200, chunk, link)
                    if m and method == "POST":
                        if "create_comment" in outer.fail:
                            code, msg = outer.fail["create_comment"]
                            return self._send(code, {"message": msg})
                        outer._next_id += 1
                        c = {"id": outer._next_id, "body": body["body"], "user": BOT}
                        outer.comments.setdefault(int(m.group(1)), []).append(c)
                        return self._send(201, c)
                    m = re.fullmatch(r"/repos/([^/]+/[^/]+)/(commits|pulls|pulls/(\d+)/commits)", path)
                    if m and method == "GET":
                        name = m.group(1)
                        if name in outer.repo_fail:
                            code, msg = outer.repo_fail[name]
                            return self._send(code, {"message": msg})
                        repo = outer.repos.get(name)
                        if repo is None:
                            return self._send(404, {"message": "Not Found"})
                        q = dict(p.split("=", 1) for p in query.split("&") if p)
                        if m.group(3):
                            items = repo["pull_commits"].get(int(m.group(3)), [])
                        elif m.group(2) == "commits":
                            items = repo["commits"]
                            if q.get("since"):
                                since = q["since"].replace("%3A", ":")
                                items = [c for c in items if c["commit"]["author"]["date"] >= since]
                        else:
                            items = [p for p in repo["pulls"] if q.get("state", "open") in ("all", p["state"])]
                        per = min(int(q.get("per_page", 30)), outer.page_cap)
                        page = int(q.get("page", 1))
                        link = {"Link": f'<http://x/?page={page + 1}>; rel="next"'} if page * per < len(items) else {}
                        return self._send(200, items[(page - 1) * per: page * per], link)
                    m = re.fullmatch(rf"/repos/{r}/issues/comments/(\d+)", path)
                    if m:
                        cid = int(m.group(1))
                        for items in outer.comments.values():
                            for c in items:
                                if c["id"] == cid:
                                    if method == "PATCH":
                                        if c["user"]["type"] != "Bot":
                                            return self._send(403, {"message": "Resource not accessible"})
                                        c["body"] = body["body"]
                                        return self._send(200, c)
                                    if method == "DELETE":
                                        items.remove(c)
                                        return self._send(204)
                        return self._send(404, {"message": "Not Found"})
                    m = re.fullmatch(rf"/repos/{r}/statuses/([0-9a-fA-F]+)", path)
                    if m and method == "POST":
                        if "status" in outer.fail:
                            code, msg = outer.fail["status"]
                            return self._send(code, {"message": msg})
                        outer.statuses.append({"sha": m.group(1), **body})
                        return self._send(201, {"state": body.get("state")})
                    return self._send(404, {"message": "Not Found"})

            do_GET = lambda self: self._handle("GET")       # noqa: E731
            do_POST = lambda self: self._handle("POST")     # noqa: E731
            do_PATCH = lambda self: self._handle("PATCH")   # noqa: E731
            do_DELETE = lambda self: self._handle("DELETE")  # noqa: E731

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._server.shutdown()
        self._server.server_close()

    # --- trợ giúp cho test ---
    def add_user_comment(self, number, body, login="student1"):
        self._next_id += 1
        c = {"id": self._next_id, "body": body, "user": {"login": login, "type": "User"}}
        self.comments.setdefault(number, []).append(c)
        return c

    def bot_comments(self, number):
        return [c for c in self.comments.get(number, []) if c["user"]["type"] == "Bot"]


def api_commit(sha, email, date, message, parents=("p",), committer_email=None, name="N"):
    """Đối tượng commit đúng hình dạng của GET /repos/{r}/commits."""
    return {"sha": sha, "parents": [{"sha": p} for p in parents],
            "commit": {"message": message,
                       "author": {"name": name, "email": email, "date": date},
                       "committer": {"name": name, "email": committer_email or email, "date": date}}}


def api_pull(number, state="open", created="2026-09-02T00:00:00Z", merged=None):
    return {"number": number, "state": state, "created_at": created, "merged_at": merged, "closed_at": merged}
