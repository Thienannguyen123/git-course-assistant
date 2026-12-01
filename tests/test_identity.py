from repo_guard.checks import identity as idn
from repo_guard.models import ERROR, WARNING
from conftest import A, B, C_OTHER_GROUP, make_commit


def codes(commit, cfg, roster=None, key=None, group=None):
    return [v.code for v in idn.check_commit_identity(commit, cfg, roster, key, group)]


# ---- Chế độ cục bộ (hook, không có khóa) ----
def test_local_valid(cfg):
    assert codes(make_commit(A), cfg) == []


def test_local_case_insensitive(cfg):
    assert codes(make_commit("2400000000001@STUDENT.TDMU.EDU.VN"), cfg) == []


def test_local_wrong_domain_and_wrong_digits(cfg):
    assert codes(make_commit("someone@gmail.com"), cfg) == ["ID_EMAIL_FORMAT"]
    assert codes(make_commit("12345@student.tdmu.edu.vn"), cfg) == ["ID_EMAIL_FORMAT"]
    assert codes(make_commit("2400000000001@student.tdmu.edu.vn.evil.com"), cfg) == ["ID_EMAIL_FORMAT"]


def test_local_missing_email(cfg):
    assert codes(make_commit(""), cfg) == ["ID_MISSING"]


def test_noreply_has_dedicated_message(cfg):
    vs = idn.check_commit_identity(make_commit("123+user@users.noreply.github.com"), cfg)
    assert [v.code for v in vs] == ["ID_NOREPLY"]
    assert "git config user.email" in vs[0].example


def test_web_merge_committer_is_exempt(cfg):
    assert codes(make_commit(A, committer="noreply@github.com"), cfg) == []


def test_mismatch_author_committer_is_warning(cfg):
    vs = idn.check_commit_identity(make_commit(A, committer=B), cfg)
    assert [(v.code, v.severity) for v in vs] == [("ID_MISMATCH", WARNING)]


def test_both_invalid_is_single_error_mentioning_both(cfg):
    vs = idn.check_commit_identity(make_commit("a@gmail.com", committer="b@yahoo.com"), cfg)
    assert len(vs) == 1 and vs[0].severity == ERROR and "Committer cũng" in vs[0].cause


def test_invalid_author_valid_committer_is_error(cfg):
    vs = idn.check_commit_identity(make_commit("a@gmail.com", committer=A), cfg)
    assert [(v.code, v.severity) for v in vs] == [("ID_EMAIL_FORMAT", ERROR)]


# ---- Chế độ đám mây (có roster + khóa) ----
def test_cloud_valid_member_same_group(cfg, roster_and_key):
    r, k = roster_and_key
    assert codes(make_commit(A), cfg, r, k, "G01") == []
    assert codes(make_commit(B), cfg, r, k, "G01") == []


def test_cloud_normalization_variants_resolve(cfg, roster_and_key):
    r, k = roster_and_key
    assert codes(make_commit(" 2400000000001@Student.TDMU.edu.vn "), cfg, r, k, "G01") == []


def test_cloud_cross_group(cfg, roster_and_key):
    r, k = roster_and_key
    vs = idn.check_commit_identity(make_commit(C_OTHER_GROUP), cfg, r, k, "G01")
    assert [v.code for v in vs] == ["ID_CROSS_GROUP"]
    assert "G02" not in vs[0].message + vs[0].cause  # không tiết lộ nhóm khác


def test_cloud_unlisted_school_email(cfg, roster_and_key):
    r, k = roster_and_key
    # đúng định dạng trường nhưng không có trong lớp => Unlisted (không phải lỗi định dạng)
    assert codes(make_commit("2499999999999@student.tdmu.edu.vn"), cfg, r, k, "G01") == ["ID_UNLISTED"]


def test_cloud_wrong_key_makes_everyone_unlisted(cfg, roster_and_key):
    r, _ = roster_and_key
    assert codes(make_commit(A), cfg, r, b"another-key-" * 4, "G01") == ["ID_UNLISTED"]


def test_cloud_without_group_skips_cross_group_check(cfg, roster_and_key):
    r, k = roster_and_key
    assert codes(make_commit(C_OTHER_GROUP), cfg, r, k, None) == []


def test_cloud_mismatch_with_valid_member_is_warning_only(cfg, roster_and_key):
    r, k = roster_and_key
    vs = idn.check_commit_identity(make_commit(A, committer=B), cfg, r, k, "G01")
    assert [(v.code, v.severity) for v in vs] == [("ID_MISMATCH", WARNING)]


def test_cloud_web_flow_committer_not_flagged(cfg, roster_and_key):
    r, k = roster_and_key
    assert codes(make_commit(A, committer="noreply@github.com"), cfg, r, k, "G01") == []


def test_classify_statuses(cfg, roster_and_key):
    r, k = roster_and_key
    assert idn.classify_email(A, cfg, r, k, "G01") == idn.VALID
    assert idn.classify_email(C_OTHER_GROUP, cfg, r, k, "G01") == idn.CROSS_GROUP
    assert idn.classify_email("x@y.vn", cfg, r, k, "G01") == idn.UNLISTED
    assert idn.classify_email("", cfg, r, k, "G01") == idn.MISSING
