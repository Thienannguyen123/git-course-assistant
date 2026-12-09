"""Máy khách GitHub REST API tối giản (chỉ dùng thư viện chuẩn, không thêm phụ thuộc).

Bảo mật:
  - Token chỉ gửi qua HTTPS (ngoại lệ: máy chủ giả lập trên localhost khi kiểm thử).
  - KHÔNG theo chuyển hướng (redirect): urllib mặc định giữ nguyên header Authorization khi
    chuyển hướng, có thể làm token bị gửi tới máy chủ khác.
  - Token không bao giờ xuất hiện trong thông báo lỗi.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request

API_VERSION = "2022-11-28"
DEFAULT_API_URL = "https://api.github.com"
_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SHA_RE = re.compile(r"^[0-9a-fA-F]{7,64}$")
STATUS_STATES = ("error", "failure", "pending", "success")


class GitHubError(RuntimeError):
    """Lỗi khi gọi GitHub API. status = 0 nếu lỗi mạng/hết thời gian."""

    def __init__(self, status: int, message: str):
        super().__init__(f"GitHub API (HTTP {status}): {message}" if status else f"GitHub API: {message}")
        self.status = status


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):  # noqa: D401 - trả None => ném HTTPError
        return None


class GitHubClient:
    def __init__(self, token: str, repo: str, api_url: str = DEFAULT_API_URL, timeout: int = 20):
        if not token or re.search(r"\s", token):
            raise GitHubError(0, "token rỗng hoặc chứa khoảng trắng")
        if not _REPO_RE.match(repo or ""):
            raise GitHubError(0, f"tên repository không hợp lệ: {repo!r} (cần dạng owner/repo)")
        parsed = urllib.parse.urlparse(api_url)
        local = (parsed.hostname or "") in _LOCAL_HOSTS
        if parsed.scheme != "https" and not (parsed.scheme == "http" and local):
            raise GitHubError(0, "api_url phải dùng https (http chỉ cho phép với localhost)")
        self._token = token
        self.repo = repo
        self.api_url = api_url.rstrip("/")
        self.timeout = timeout
        handlers: list = [_NoRedirect()]
        if local:  # tránh cấu hình proxy của hệ thống chen vào kết nối localhost
            handlers.append(urllib.request.ProxyHandler({}))
        self._opener = urllib.request.build_opener(*handlers)

    # ---------------- mức thấp ----------------
    def _request(self, method: str, path: str, body: dict | None = None,
                 query: dict | None = None) -> tuple[object, dict]:
        url = self.api_url + path + (("?" + urllib.parse.urlencode(query)) if query else "")
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
            "User-Agent": "repo-guard/0.1",
            **({"Content-Type": "application/json; charset=utf-8"} if data is not None else {}),
        })
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                raw = resp.read()
                headers = {k.lower(): v for k, v in resp.headers.items()}
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                payload = json.loads(exc.read(4000).decode("utf-8", "replace"))
                detail = str(payload.get("message", ""))[:300]
            except (ValueError, AttributeError, OSError):
                pass
            raise GitHubError(exc.code, detail or exc.reason or "lỗi không rõ") from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise GitHubError(0, f"không kết nối được ({type(exc).__name__})") from None
        try:
            return (json.loads(raw.decode("utf-8")) if raw else None), headers
        except ValueError:
            raise GitHubError(0, "phản hồi không phải JSON hợp lệ") from None

    # ---------------- phân trang ----------------
    def _paginate(self, path: str, query: dict | None = None, per_page: int = 100,
                  max_pages: int = 10, strict: bool = False) -> list[dict]:
        """Gom mọi trang theo header Link. strict=True: vượt max_pages thì BÁO LỖI thay vì cắt bớt im lặng
        (dùng cho thống kê, nơi thiếu dữ liệu sẽ làm sai số liệu mà không ai biết)."""
        out: list[dict] = []
        for page in range(1, max_pages + 1):
            data, headers = self._request("GET", path, query={**(query or {}), "per_page": per_page, "page": page})
            if not isinstance(data, list):
                raise GitHubError(0, "phản hồi danh sách không hợp lệ")
            out += data
            if 'rel="next"' not in headers.get("link", ""):
                return out
        if strict:
            raise GitHubError(0, f"dữ liệu vượt giới hạn {max_pages} trang x {per_page} mục; "
                                 "thu hẹp khoảng thời gian bằng 'since' hoặc tăng giới hạn")
        return out

    # ---------------- bình luận ----------------
    def list_issue_comments(self, number: int, per_page: int = 100, max_pages: int = 10) -> list[dict]:
        """Mọi bình luận của PR/issue (PR dùng chung API bình luận với issue)."""
        return self._paginate(f"/repos/{self.repo}/issues/{int(number)}/comments", None, per_page, max_pages)

    def create_issue_comment(self, number: int, body: str) -> dict:
        data, _ = self._request("POST", f"/repos/{self.repo}/issues/{int(number)}/comments", {"body": body})
        return data  # type: ignore[return-value]

    def update_issue_comment(self, comment_id: int, body: str) -> dict:
        data, _ = self._request("PATCH", f"/repos/{self.repo}/issues/comments/{int(comment_id)}", {"body": body})
        return data  # type: ignore[return-value]

    def delete_issue_comment(self, comment_id: int) -> None:
        self._request("DELETE", f"/repos/{self.repo}/issues/comments/{int(comment_id)}")

    # ---------------- commit status ----------------
    def create_commit_status(self, sha: str, state: str, context: str, description: str,
                             target_url: str | None = None) -> dict:
        """Gắn trạng thái lên commit (dùng làm 'required status check' trong Rulesets)."""
        if not _SHA_RE.match(sha or ""):
            raise GitHubError(0, f"SHA commit không hợp lệ: {sha!r}")
        if state not in STATUS_STATES:
            raise GitHubError(0, f"state phải thuộc {STATUS_STATES}")
        body = {"state": state, "context": context, "description": description[:140]}
        if target_url:
            body["target_url"] = target_url
        data, _ = self._request("POST", f"/repos/{self.repo}/statuses/{sha}", body)
        return data  # type: ignore[return-value]

    # ---------------- dữ liệu cho Dashboard (chỉ đọc) ----------------
    def list_repo_commits(self, since: str | None = None, per_page: int = 100, max_pages: int = 50) -> list[dict]:
        """Commit của nhánh mặc định (API không liệt kê commit của mọi nhánh)."""
        return self._paginate(f"/repos/{self.repo}/commits", {"since": since} if since else None,
                              per_page, max_pages, strict=True)

    def list_pulls(self, state: str = "all", per_page: int = 100, max_pages: int = 50) -> list[dict]:
        return self._paginate(f"/repos/{self.repo}/pulls", {"state": state, "sort": "created", "direction": "asc"},
                              per_page, max_pages, strict=True)

    def list_pull_commits(self, number: int, per_page: int = 100, max_pages: int = 5) -> list[dict]:
        return self._paginate(f"/repos/{self.repo}/pulls/{int(number)}/commits", None, per_page, max_pages, strict=True)
