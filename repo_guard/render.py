"""Hiển thị kết quả cho sinh viên (văn bản) và cho máy đọc (JSON)."""
from __future__ import annotations

import json

from .models import ERROR, CommitResult, Violation


def format_violation(v: Violation, indent: str = "    ") -> str:
    icon = "LOI" if v.severity == ERROR else "CANH BAO"
    lines = [f"{indent}[{icon}] {v.code}: {v.message}",
             f"{indent}  Nguyên nhân: {v.cause}",
             f"{indent}  Cách khắc phục: {v.fix}"]
    if v.example:
        lines.append(f"{indent}  Ví dụ:")
        lines += [f"{indent}    {l}" for l in v.example.split("\n")]
    return "\n".join(lines)


def format_violations(violations: list[Violation]) -> str:
    return "\n".join(format_violation(v, indent="  ") for v in violations)


def format_text(results: list[CommitResult]) -> str:
    from .checker import summarize
    out: list[str] = []
    for r in results:
        if r.skipped or not r.violations:
            continue
        mark = "x" if not r.passed else "!"
        out.append(f"[{mark}] {r.commit.sha[:7]}  {r.commit.subject}")
        out += [format_violation(v) for v in r.violations]
    s = summarize(results)
    status = "PASSED" if s["passed"] else "FAILED"
    out.append(f"\nKết quả: {status} - {s['checked']} commit được kiểm tra "
               f"({s['skipped']} bỏ qua), {s['errors']} lỗi, {s['warnings']} cảnh báo.")
    return "\n".join(out)


def format_json(results: list[CommitResult]) -> str:
    from .checker import summarize
    return json.dumps({
        "summary": summarize(results),
        "commits": [{
            "sha": r.commit.sha, "subject": r.commit.subject, "skipped": r.skipped,
            "passed": r.passed, "violations": [v.to_dict() for v in r.violations],
        } for r in results],
    }, indent=2, ensure_ascii=False)
