import pytest

from repo_guard.checks.commit_message import check_commit_message, parse_header
from repo_guard.models import ERROR, WARNING


def codes(msg, cfg, **kw):
    return [v.code for v in check_commit_message(msg, cfg, **kw)]


@pytest.mark.parametrize("msg", [
    "feat: add login", "fix(api): handle empty response", "feat(auth)!: drop old token",
    "docs: update readme", "style: format code", "refactor(core): split module",
    "perf: faster parse", "test: add unit tests", "build: bump deps", "ci: add workflow",
    "chore: cleanup", "revert: undo change",
    "feat: add login\n\nLong body explaining the change.",
    "feat: thêm chức năng đăng nhập",
])
def test_valid_messages(msg, cfg):
    assert codes(msg, cfg) == []


@pytest.mark.parametrize("msg,expected", [
    ("", "MSG_EMPTY"), ("   \n\n", "MSG_EMPTY"),
    ("update", "MSG_FORMAT"), ("fix bug", "MSG_FORMAT"), ("code moi", "MSG_FORMAT"),
    ("feat:", "MSG_NO_DESCRIPTION"), ("feat(auth):", "MSG_NO_DESCRIPTION"),
    ("feat:x", "MSG_FORMAT"), ("feat : x", "MSG_FORMAT"), ("feat(): x", "MSG_FORMAT"),
    ("Feat: x", "MSG_BAD_TYPE"), ("feet: x", "MSG_BAD_TYPE"), ("added: x", "MSG_BAD_TYPE"),
])
def test_invalid_messages(msg, expected, cfg):
    assert expected in codes(msg, cfg)


def test_empty_description_in_multiline_message(cfg):
    assert "MSG_NO_DESCRIPTION" in codes("feat: \n\nbody", cfg)


def test_bad_type_suggests_closest(cfg):
    v = check_commit_message("feet: x", cfg)[0]
    assert "feat" in v.cause and v.severity == ERROR


def test_format_error_gives_specific_cause_and_example(cfg):
    by_msg = {m: check_commit_message(m, cfg)[0] for m in ["feat:x", "feat : x", "update", "feat(): x"]}
    assert "khoảng trắng sau" in by_msg["feat:x"].message
    assert "trước dấu" in by_msg["feat : x"].message
    assert "':'" in by_msg["update"].cause
    assert "Scope rỗng" == by_msg["feat(): x"].message
    assert all(v.example and v.fix for v in by_msg.values())


def test_subject_length_boundary_72_vs_73(cfg):
    ok = "feat: " + "a" * 66      # đúng 72
    too_long = "feat: " + "a" * 67  # 73
    assert len(ok) == 72 and len(too_long) == 73
    assert codes(ok, cfg) == []
    assert codes(too_long, cfg) == ["MSG_TOO_LONG"]


def test_length_counts_characters_not_bytes(cfg):
    msg = "feat: " + "ế" * 66   # 72 ký tự nhưng nhiều byte hơn
    assert len(msg) == 72 and codes(msg, cfg) == []


def test_custom_max_length(cfg):
    cfg.max_subject_length = 20
    assert "MSG_TOO_LONG" in codes("feat: " + "a" * 20, cfg)


def test_long_body_is_not_limited(cfg):
    assert codes("feat: ok\n\n" + "x" * 500, cfg) == []


def test_body_without_blank_line_is_warning_only(cfg):
    vs = check_commit_message("feat: ok\nbody right below", cfg)
    assert [v.code for v in vs] == ["MSG_BODY_SEPARATOR"] and vs[0].severity == WARNING


def test_strip_comments_for_commit_msg_hook(cfg):
    editor_text = "feat: add x\n\n# Please enter the commit message\n# lines starting with '#'\n"
    assert codes(editor_text, cfg, strip_comments=True) == []
    only_comments = "# nothing here\n# really\n"
    assert codes(only_comments, cfg, strip_comments=True) == ["MSG_EMPTY"]


def test_crlf_messages_from_windows(cfg):
    assert codes("feat: add x\r\n\r\nbody\r\n", cfg) == []


def test_parse_header():
    assert parse_header("feat(auth)!: x") == {"type": "feat", "scope": "auth", "breaking": True, "description": "x"}
    assert parse_header("nonsense") is None


def test_multiple_errors_reported_together(cfg):
    got = codes("Feet: " + "a" * 80, cfg)
    assert "MSG_BAD_TYPE" in got and "MSG_TOO_LONG" in got


@pytest.mark.parametrize("evil", ["$(touch pwned)", "`id`", '"; rm -rf ~; "', "a && b | c"])
def test_suggested_commands_never_embed_user_text(evil, cfg):
    """Ví dụ lệnh được sao chép-dán: không được chứa văn bản do người dùng nhập."""
    for v in check_commit_message(f"Feet: {evil}", cfg):
        assert evil not in v.example and "$(" not in v.example and "`" not in v.example
