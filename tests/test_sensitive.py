import pytest

from repo_guard.checks import sensitive as s
from repo_guard.gitlog import parse_added_lines
from conftest import ROOT

# Giá trị bí mật mẫu được GHÉP lúc chạy để chính file test này không bị quét trúng
GH_TOKEN = "gh" + "p_" + "a" * 36
AWS_KEY = "AK" + "IA" + "ABCDEFGHIJKLMNOP"
PRIV = "-----BEGIN " + "RSA PRIVATE KEY-----"
PWD_LINE = "DB_PASSWORD = " + '"' + "hunter2hunter2" + '"'
ENV_LINE = "REPO_GUARD_HMAC_" + "KEY=" + "a1b2" * 8


@pytest.mark.parametrize("line", [GH_TOKEN, "x = '" + GH_TOKEN + "'", AWS_KEY, PRIV, PWD_LINE,
                                  ENV_LINE, 'api_key: "' + "k8s9d7f6g5h4j3" + '"',
                                  '"secret": "' + "Zm9vYmFyYmF6" + '"'])
def test_detects_secrets(line):
    assert s.scan_line(line) is not None


@pytest.mark.parametrize("line", [
    "REPO_GUARD_HMAC_KEY=", "ASSIGNED_GROUP_ID=G01", 'password = os.environ["PW"]',
    'password = "changeme123"', 'api_key = "your-api-key-here"', "TOKEN=${TOKEN}",
    'password = "short"', 'token = "<paste token>"', "def hash_password(raw):",
    "token = get_token()", "# secret sauce", 'key = "abc"', "x = 1",
    PWD_LINE + "  # repo-guard: allow-secret",
    "TOKEN_X = '{value}'", 'password = f"{user_password}"', 'api_key = "{{ api_key }}"',
])
def test_ignores_safe_lines(line):
    assert s.scan_line(line) is None


def test_very_long_line_is_handled():
    assert s.scan_line("a" * 100000) is None
    assert s.scan_line(GH_TOKEN + " " + "a" * 100000) is not None  # token nằm trong 2000 ký tự đầu


# ---------- đường dẫn ----------
def kinds(paths, cfg, sizes=None):
    return [(v.code, v.message) for v in s.check_staged_paths(paths, sizes or {}, cfg)]


@pytest.mark.parametrize("path", [".env", "config/.env", ".env.production", "server.PEM", "id_rsa",
                                  "keys/Prod.KEY", "roster.csv", "data/mapping.private.csv"])
def test_secret_files_flagged(path, cfg):
    assert [c for c, _ in kinds([path], cfg)] == ["FILE_SECRET"]


@pytest.mark.parametrize("path", [".env.example", ".env.sample", "sample_data/roster.sample.csv",
                                  "src/app.py", "README.md", "docs/environment.md", "keyboard.py"])
def test_safe_files_pass(path, cfg):
    assert kinds([path], cfg) == []


@pytest.mark.parametrize("path", ["app.exe", "lib/a.dll", "Main.class", "x.pyc", "debug.log", "Thumbs.db", ".DS_Store"])
def test_forbidden_files_flagged(path, cfg):
    assert [c for c, _ in kinds([path], cfg)] == ["FILE_FORBIDDEN"]


def test_forbidden_dirs_aggregated_once_with_count(cfg):
    paths = [f"node_modules/pkg/f{i}.js" for i in range(50)] + ["src/__pycache__/a.cpython-312.pyc", "ok.py"]
    out = kinds(paths, cfg)
    assert len(out) == 2
    assert any("node_modules/ (50" in m for _, m in out)


def test_large_file(cfg):
    big = 6 * 1024 * 1024
    out = kinds(["data.bin", "small.txt"], cfg, {"data.bin": big, "small.txt": 10})
    assert [c for c, _ in out] == ["FILE_TOO_LARGE"] and "6.0 MB" in out[0][1]
    assert kinds(["edge.bin"], cfg, {"edge.bin": 5 * 1024 * 1024}) == []  # đúng ngưỡng thì cho qua


def test_listing_is_capped(cfg):
    vs = s.check_staged_paths([f"k{i}.pem" for i in range(25)], {}, cfg)
    assert len(vs) == s.MAX_LISTED + 1 and "và 15" in vs[-1].message


def test_custom_config_changes_rules(cfg):
    cfg.secret_file_patterns = ["*.secret"]
    cfg.file_allowlist = []
    assert kinds([".env"], cfg) == [] and kinds(["a.secret"], cfg)


# ---------- diff ----------
DIFF = """diff --git a/a.py b/a.py
index 111..222 100644
--- a/a.py
+++ b/a.py
@@ -1,0 +2,2 @@
+first added
+++ looks like a header but is content
@@ -10 +12 @@ def f():
-old
+new
diff --git a/new file.txt b/new file.txt
new file mode 100644
--- /dev/null
+++ b/new file.txt\t
@@ -0,0 +1,2 @@
+hello
+world
diff --git a/gone.txt b/gone.txt
deleted file mode 100644
--- a/gone.txt
+++ /dev/null
@@ -1,2 +0,0 @@
-bye
-bye
diff --git a/img.png b/img.png
Binary files differ
"""


def test_parse_added_lines():
    got = parse_added_lines(DIFF)
    assert got == [
        ("a.py", 2, "first added"),
        ("a.py", 3, "++ looks like a header but is content"),
        ("a.py", 12, "new"),
        ("new file.txt", 1, "hello"),
        ("new file.txt", 2, "world"),
    ]


def test_scan_added_lines_hides_value_and_reports_location(cfg):
    vs = s.scan_added_lines([("src/db.py", 7, PWD_LINE), ("src/ok.py", 1, "x = 1"),
                             ("node_modules/a.js", 1, GH_TOKEN)], cfg)
    assert len(vs) == 1 and "src/db.py:7" in vs[0].message
    assert "hunter2hunter2" not in repr(vs[0])


def test_scan_skip_paths(cfg):
    assert s.scan_added_lines([("big.txt", 1, GH_TOKEN)], cfg, {"big.txt"}) == []


def test_project_itself_has_no_false_positives(cfg):
    """Kiểm tra thực tế: quét toàn bộ mã nguồn dự án này, kỳ vọng 0 báo nhầm."""
    offenders = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or ".git" in path.parts or "__pycache__" in path.parts \
                or ".pytest_cache" in path.parts or path.suffix not in {".py", ".md", ".json", ".csv", ".txt", ".ini", ".example"}:
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if s.scan_line(line):
                offenders.append(f"{path.relative_to(ROOT)}:{n}")
    assert offenders == []


@pytest.mark.parametrize("name", ["$(touch x).pem", "a;b.pem", 'q".pem', "`id`.pem", "-rf.pem"])
def test_suggested_commands_never_embed_dangerous_filenames(name, cfg):
    from repo_guard.utils import safe_shell_arg
    for v in s.check_staged_paths([name], {}, cfg):
        assert not any(c in v.example for c in ("$(", "`", ";")) and "<tên-tệp>" in v.example
    assert safe_shell_arg("tài liệu/báo cáo (1).md") == "tài liệu/báo cáo (1).md"
    assert safe_shell_arg("") == "<tên-tệp>" and safe_shell_arg("--force") == "<tên-tệp>"
