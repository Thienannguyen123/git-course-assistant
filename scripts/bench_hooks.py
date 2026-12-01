"""Đo thời gian chạy của 3 Git Hooks (mục tiêu của đề cương: dưới 0,3 giây mỗi hook).

Chạy:  python scripts/bench_hooks.py [số_lần]
Mỗi hook được gọi như Git gọi (qua sh), trong một repo tạm có sẵn vài file đã stage.
Kết quả phụ thuộc máy: hãy chạy trên chính máy Windows của bạn.
"""
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from repo_guard import gitlog, hooks  # noqa: E402

ENV = dict(os.environ, GIT_AUTHOR_NAME="Bench", GIT_COMMITTER_NAME="Bench",
           GIT_AUTHOR_EMAIL="2400000000001@student.tdmu.edu.vn",
           GIT_COMMITTER_EMAIL="2400000000001@student.tdmu.edu.vn")


def find_sh():
    """sh trong PATH, hoặc sh đi kèm Git for Windows (nằm cạnh thư mục chứa git.exe)."""
    found = shutil.which("sh")
    if found:
        return found
    git_exe = shutil.which("git")
    if git_exe:
        base = Path(git_exe).resolve().parent.parent
        for rel in ("usr/bin/sh.exe", "bin/sh.exe"):
            if (base / rel).exists():
                return str(base / rel)
    sys.exit("Không tìm thấy 'sh'. Cài Git for Windows và thêm vào PATH.")


def git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, env=ENV, check=True, capture_output=True)


def timed(cmd, repo, stdin=""):
    t = time.perf_counter()
    subprocess.run(cmd, cwd=repo, env=ENV, input=stdin, capture_output=True,
                   text=True, encoding="utf-8", errors="replace")
    return (time.perf_counter() - t) * 1000


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        git(repo, "init", "-q", "-b", "main")
        hooks.install(cwd=repo)
        for i in range(10):
            (repo / f"module_{i}.py").write_text("\n".join(f"x{j} = {j}" for j in range(200)) + "\n", encoding="utf-8")
        git(repo, "add", "-A")
        msg = repo / "msg.txt"
        msg.write_text("feat(core): add modules\n", encoding="utf-8")
        hk = repo / ".git" / "hooks"
        sh = [find_sh()]
        cases = {
            "pre-commit (10 file đã stage)": (sh + [str(hk / "pre-commit")], ""),
            "commit-msg": (sh + [str(hk / "commit-msg"), str(msg)], ""),
            "pre-push": (sh + [str(hk / "pre-push"), "origin", "x"],
                         "refs/heads/feature/x " + "a" * 40 + " refs/heads/feature/x " + "0" * 40 + "\n"),
        }
        print(f"Python {sys.version.split()[0]} | {n} lần mỗi mục | mục tiêu < 300 ms\n")
        print("Chi phí nền (không phải mã của repo-guard):")
        base_cases = {
            "sh -c true (khởi động sh)": [find_sh(), "-c", "true"],
            "python -c pass (khởi động Python)": [sys.executable, "-c", "pass"],
            "python + import repo_guard.hooks": [sys.executable, "-c",
                f"import sys;sys.path.insert(0,{str(ROOT)!r});import repo_guard.hooks"],
            "git --version (1 lần tạo tiến trình git)": ["git", "--version"],
        }
        for name, cmd in base_cases.items():
            timed(cmd, repo)
            xs = sorted(timed(cmd, repo) for _ in range(n))
            print(f"  {name:<44}{statistics.median(xs):>6.0f}ms")
        cmds = [["var", "GIT_AUTHOR_IDENT"], ["var", "GIT_COMMITTER_IDENT"],
                ["rev-parse", "--git-path", "MERGE_HEAD"], gitlog.STAGED_NAMES_CMD]
        os.environ.update({k: v for k, v in ENV.items() if k.startswith("GIT_")})

        def ms(fn):
            fn()
            xs = sorted((lambda t0: (fn(), (time.perf_counter() - t0) * 1000)[1])(time.perf_counter())
                        for _ in range(n))
            return statistics.median(xs)
        serial = ms(lambda: [gitlog.run_git(c, repo) for c in cmds])
        parallel = ms(lambda: gitlog.run_git_parallel(cmds, repo))
        print("\nA/B: 4 lệnh git độc lập của pre-commit")
        print(f"  nối tiếp (từng lệnh một)                  {serial:>6.0f}ms")
        print(f"  song song (cách hook đang dùng)           {parallel:>6.0f}ms"
              + ("   <-- CHẬM HƠN nối tiếp, cần đổi cách làm" if parallel > serial * 1.05 else ""))
        print("\nCác hook (đã gồm chi phí nền ở trên):")
        print(f"{'hook':<32}{'trung vị':>10}{'p95':>10}{'tối đa':>10}")
        for name, (cmd, stdin) in cases.items():
            timed(cmd, repo, stdin)  # làm nóng
            xs = sorted(timed(cmd, repo, stdin) for _ in range(n))
            p95 = xs[min(len(xs) - 1, int(len(xs) * 0.95))]
            print(f"{name:<32}{statistics.median(xs):>8.0f}ms{p95:>8.0f}ms{xs[-1]:>8.0f}ms")


if __name__ == "__main__":
    main()
