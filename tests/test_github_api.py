import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from fake_github import FakeGitHub
from repo_guard.github_api import GitHubClient, GitHubError


@pytest.fixture
def gh():
    with FakeGitHub() as fake:
        yield fake


def client(fake, **kw):
    return GitHubClient("test-token", "org/repo", api_url=fake.url, **kw)


def test_comment_crud_roundtrip(gh):
    c = client(gh)
    made = c.create_issue_comment(7, "xin chào ế đ")
    assert made["body"] == "xin chào ế đ"            # Unicode đi qua nguyên vẹn
    assert [x["id"] for x in c.list_issue_comments(7)] == [made["id"]]
    c.update_issue_comment(made["id"], "đã sửa")
    assert c.list_issue_comments(7)[0]["body"] == "đã sửa"
    c.delete_issue_comment(made["id"])
    assert c.list_issue_comments(7) == []


def test_pagination_follows_link_header(gh):
    gh.page_cap = 2
    c = client(gh)
    for i in range(5):
        gh.add_user_comment(3, f"c{i}")
    assert [x["body"] for x in c.list_issue_comments(3, per_page=2)] == [f"c{i}" for i in range(5)]
    assert sum(1 for m, p in gh.requests if m == "GET") == 3


def test_max_pages_is_a_hard_cap(gh):
    gh.page_cap = 1
    for i in range(10):
        gh.add_user_comment(3, f"c{i}")
    assert len(client(gh).list_issue_comments(3, per_page=1, max_pages=4)) == 4


def test_commit_status(gh):
    client(gh).create_commit_status("a" * 40, "failure", "repo-guard", "x" * 300, "https://example.com/run/1")
    s = gh.statuses[0]
    assert s["state"] == "failure" and s["context"] == "repo-guard" and len(s["description"]) == 140


@pytest.mark.parametrize("sha,state", [("zz", "success"), ("a" * 40, "ok"), ("", "success"), ("--x", "success")])
def test_commit_status_validates_input_before_any_request(gh, sha, state):
    with pytest.raises(GitHubError):
        client(gh).create_commit_status(sha, state, "ctx", "d")
    assert gh.requests == []


def test_http_errors_are_mapped_with_status_and_message(gh):
    gh.fail["create_comment"] = (403, "Resource not accessible by integration")
    with pytest.raises(GitHubError) as e:
        client(gh).create_issue_comment(1, "x")
    assert e.value.status == 403 and "not accessible" in str(e.value)
    with pytest.raises(GitHubError) as e:
        client(gh).delete_issue_comment(424242)
    assert e.value.status == 404


def test_bad_token_gives_401_without_leaking_it(gh):
    c = GitHubClient("wrong-secret-token-xyz", "org/repo", api_url=gh.url)
    with pytest.raises(GitHubError) as e:
        c.list_issue_comments(1)
    assert e.value.status == 401 and "wrong-secret-token-xyz" not in str(e.value)


def test_network_error_is_wrapped():
    c = GitHubClient("t", "org/repo", api_url="http://127.0.0.1:1", timeout=2)
    with pytest.raises(GitHubError) as e:
        c.list_issue_comments(1)
    assert e.value.status == 0 and "t" != str(e.value)


@pytest.mark.parametrize("token,repo,url", [
    ("", "org/repo", "https://api.github.com"), ("a b", "org/repo", "https://api.github.com"),
    ("t", "not-a-repo", "https://api.github.com"), ("t", "a/b/c", "https://api.github.com"),
    ("t", "org/repo", "http://api.github.com"), ("t", "org/repo", "ftp://x"),
    ("t", "org/repo", "http://evil.example.com"),
])
def test_constructor_rejects_unsafe_configuration(token, repo, url):
    with pytest.raises(GitHubError):
        GitHubClient(token, repo, api_url=url)


def test_redirects_are_not_followed_so_token_cannot_leak():
    """Máy chủ B ghi lại header; máy chủ A chuyển hướng sang B. Token KHÔNG được tới B."""
    seen = {}

    class B(BaseHTTPRequestHandler):
        def do_GET(self):
            seen["auth"] = self.headers.get("Authorization")
            self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"[]")

        def log_message(self, *a):
            pass
    b = HTTPServer(("127.0.0.1", 0), B)
    threading.Thread(target=b.serve_forever, daemon=True).start()

    class A(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{b.server_address[1]}/stolen")
            self.send_header("Content-Length", "0"); self.end_headers()

        def log_message(self, *a):
            pass
    a = HTTPServer(("127.0.0.1", 0), A)
    threading.Thread(target=a.serve_forever, daemon=True).start()
    try:
        c = GitHubClient("super-secret", "org/repo", api_url=f"http://127.0.0.1:{a.server_address[1]}")
        with pytest.raises(GitHubError) as e:
            c.list_issue_comments(1)
        assert e.value.status == 302 and "auth" not in seen
    finally:
        a.shutdown(); b.shutdown()


def test_non_json_response_is_an_error():
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200); self.send_header("Content-Length", "5"); self.end_headers(); self.wfile.write(b"<html")

        def log_message(self, *a):
            pass
    s = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        with pytest.raises(GitHubError):
            GitHubClient("t", "org/repo", api_url=f"http://127.0.0.1:{s.server_address[1]}").list_issue_comments(1)
    finally:
        s.shutdown()


def test_request_headers_follow_github_conventions(gh):
    captured = {}
    orig = gh._server.RequestHandlerClass.do_GET

    def spy(self):
        captured.update({k: self.headers.get(k) for k in ("Accept", "X-GitHub-Api-Version", "User-Agent")})
        return orig(self)
    gh._server.RequestHandlerClass.do_GET = spy
    client(gh).list_issue_comments(1)
    assert captured["Accept"] == "application/vnd.github+json"
    assert captured["X-GitHub-Api-Version"] == "2022-11-28" and captured["User-Agent"].startswith("repo-guard")


def test_json_body_is_utf8(gh):
    client(gh).create_issue_comment(1, "đề tài ✅")
    assert gh.comments[1][0]["body"] == "đề tài ✅"
    assert json.dumps("✅")  # sanity
