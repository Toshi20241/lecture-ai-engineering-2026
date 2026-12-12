"""第8回の発展確認用に、出典指示の削除コミットと復旧コミットを作る。

  python -m scripts.lec08_ci_demo prepare
  python -m scripts.lec08_ci_demo restore

ローカルのGit操作だけを行う。push・PR作成・API呼出しは行わない。
変更対象は app/agent.py の指定された出典指示1行だけ。
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlparse

from scripts.lec08_run import LINE


ROOT = Path(__file__).resolve().parent.parent
EXPECTED_REPOSITORY = "Toshi20241/lecture-ai-engineering-2026"
BASE_BRANCH = "lec08"
TEST_BRANCH = "lec08-gate-test"
TARGET = "app/agent.py"


class DemoError(RuntimeError):
    pass


def git(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    try:
        result = subprocess.run(["git", *args], cwd=ROOT, text=True, encoding="utf-8",
                                errors="replace", capture_output=True, timeout=90)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise DemoError("Gitの操作を完了できません。リポジトリの状態を確認してください。") from exc
    if check and result.returncode:
        raise DemoError(f"Gitの {args[0]} が完了しませんでした。git status で状態を確認してください。")
    return result


def head() -> str:
    return git("rev-parse", "HEAD").stdout.strip()


def branch() -> str:
    return git("branch", "--show-current").stdout.strip()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def state_dir() -> Path:
    return ROOT / ".cache/mlflow/lec08-ci-demo"


def save_state(info: dict) -> None:
    folder = state_dir()
    folder.mkdir(parents=True, exist_ok=True)
    temporary = folder / "manifest.tmp"
    temporary.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(folder / "manifest.json")


def ensure_repository() -> None:
    top = git("rev-parse", "--show-toplevel").stdout.strip()
    if Path(top).resolve() != ROOT.resolve():
        raise DemoError("このスクリプトはリポジトリ直下の scripts に配置してください。")
    value = git("remote", "get-url", "origin").stdout.strip()
    if value.startswith("git@github.com:"):
        name = value.removeprefix("git@github.com:")
    else:
        parsed = urlparse(value)
        if parsed.hostname != "github.com" or parsed.scheme not in ("https", "ssh"):
            raise DemoError("origin が提出用のGitHub forkではありません。")
        name = parsed.path.strip("/")
    if name.removesuffix(".git").casefold() != EXPECTED_REPOSITORY.casefold():
        raise DemoError(f"origin が {EXPECTED_REPOSITORY} ではないため停止しました。")
    # 状態・バックアップが誤ってコミットされない場所であることを確認。
    ignored = git("check-ignore", "--quiet", ".cache/mlflow/lec08-ci-demo/manifest.json", check=False)
    if ignored.returncode:
        raise DemoError(".cache/mlflow/ がGitの除外対象ではありません。第8回の.gitignoreを確認してください。")


def ensure_clean() -> None:
    # 未追跡のインストーラなどは触らず、既存の追跡ファイルの変更だけを検査する。
    if git("status", "--porcelain", "--untracked-files=no").stdout.strip():
        raise DemoError("未コミットの変更があります。作業を保存してから実行してください。既存の変更は触っていません。")


def remove_instruction(before: bytes) -> bytes:
    try:
        lines = before.decode("utf-8").splitlines(keepends=True)
    except UnicodeDecodeError as exc:
        raise DemoError("app/agent.py の文字コードを確認できません。") from exc
    indices = [i for i, line in enumerate(lines) if line.rstrip("\r\n") == LINE]
    if len(indices) != 1:
        raise DemoError("指定の出典指示1行が一意に見つかりません。agent.pyを変更せず停止しました。")
    return "".join(line for i, line in enumerate(lines) if i != indices[0]).encode("utf-8")


def only_target_changed(commit: str) -> bool:
    paths = git("diff-tree", "--no-commit-id", "--name-only", "-r", commit).stdout.splitlines()
    return paths == [TARGET]


def rollback_uncommitted_prepare(info: dict, before: bytes, during: bytes) -> bool:
    """今回の未コミット変更だけを戻す。他の変更や新コミットがあれば触らない。"""
    try:
        if branch() != TEST_BRANCH or head() != info["base_commit"]:
            return False
        current = (ROOT / TARGET).read_bytes()
        if current not in (before, during):
            return False
        git("restore", "--staged", "--", TARGET)
        (ROOT / TARGET).write_bytes(before)
        if git("status", "--porcelain", "--untracked-files=no").stdout.strip():
            return False
        git("switch", BASE_BRANCH)
        # この処理で新規作成し、コミットが増えていないブランチだけを削除する。
        git("branch", "-d", TEST_BRANCH)
        return True
    except (DemoError, OSError):
        return False


def prepare() -> None:
    ensure_repository()
    if branch() != BASE_BRANCH:
        raise DemoError("先に git switch lec08 で提出用ブランチに切り替えてください。")
    ensure_clean()
    if git("show-ref", "--verify", "--quiet", f"refs/heads/{TEST_BRANCH}", check=False).returncode == 0:
        raise DemoError("lec08-gate-test は既にあります。既存ブランチを変更せず停止しました。")
    if git("show-ref", "--verify", "--quiet", f"refs/remotes/origin/{TEST_BRANCH}", check=False).returncode == 0:
        raise DemoError("origin/lec08-gate-test が既にあります。既存の確認作業と衝突するため停止しました。")
    for name in (TARGET, ".github/workflows/gate.yml"):
        if git("ls-files", "--error-unmatch", "--", name, check=False).returncode:
            raise DemoError(f"{name} を先にlec08ブランチへcommitしてください。")
    manifest = state_dir() / "manifest.json"
    if manifest.exists():
        old = json.loads(manifest.read_text(encoding="utf-8"))
        if old.get("status") != "aborted_cleanly":
            raise DemoError("前回のCI確認の記録が残っています。既存の作業を保護して停止しました。")
    before = (ROOT / TARGET).read_bytes()
    during = remove_instruction(before)
    info = {
        "schema_version": "lec08-ci-demo-v1", "repository": EXPECTED_REPOSITORY,
        "base_branch": BASE_BRANCH, "test_branch": TEST_BRANCH, "base_commit": head(),
        "before_sha256": sha(before), "during_sha256": sha(during),
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "status": "preparing",
    }
    state_dir().mkdir(parents=True, exist_ok=True)
    (state_dir() / "agent.before.py").write_bytes(before)
    save_state(info)
    created = False
    try:
        git("switch", "-c", TEST_BRANCH)
        created = True
        (ROOT / TARGET).write_bytes(during)
        git("add", "--", TARGET)
        # --only と明示パスで、他のファイルがコミットに入ることを防ぐ。
        git("commit", "--only", "-m", "第8回 発展: 出典の指示を消す（ゲート確認用）", "--", TARGET)
        deletion = head()
        if (ROOT / TARGET).read_bytes() != during or not only_target_changed(deletion):
            raise DemoError("commit後の変更が想定と異なります。記録を残して停止しました。")
        if git("rev-parse", "HEAD^").stdout.strip() != info["base_commit"]:
            raise DemoError("commit中にHEADが変わりました。記録を残して停止しました。")
        info.update(status="prepared", deletion_commit=deletion)
        save_state(info)
    except (DemoError, OSError) as exc:
        reverted = rollback_uncommitted_prepare(info, before, during) if created else True
        info["status"] = "aborted_cleanly" if reverted else "interrupted_check_git_status"
        save_state(info)
        raise DemoError(f"準備を停止しました。{'今回の未コミット変更は復旧しました。' if reverted else 'バックアップを残しました。git status を確認してください。'}") from exc
    print(f"出典指示1行だけの削除をcommitしました: {info['deletion_commit'][:12]}")
    print("次: git push -u origin lec08-gate-test")
    print("次に、自分のforkで lec08-gate-test → lec08 の確認用PRを作成します。")
    print("Actionsの段階0成功・段階1失敗を確認してから restore を実行してください。")


def restore() -> None:
    ensure_repository()
    manifest = state_dir() / "manifest.json"
    if not manifest.exists():
        raise DemoError("この補助スクリプトで作成した削除commitの記録がありません。")
    info = json.loads(manifest.read_text(encoding="utf-8"))
    if (info.get("schema_version") != "lec08-ci-demo-v1" or info.get("repository") != EXPECTED_REPOSITORY
            or info.get("base_branch") != BASE_BRANCH or info.get("test_branch") != TEST_BRANCH):
        raise DemoError("CI確認の記録が一致しません。既存の作業を変更せず停止しました。")
    if branch() != TEST_BRANCH:
        raise DemoError("lec08-gate-test ブランチで実行してください。")
    ensure_clean()
    before = (state_dir() / "agent.before.py").read_bytes()
    if sha(before) != info.get("before_sha256"):
        raise DemoError("バックアップの整合性を確認できません。")
    if info.get("status") == "restored" and head() == info.get("restored_commit"):
        if (ROOT / TARGET).read_bytes() != before:
            raise DemoError("復旧済みの記録とagent.pyが一致しません。")
        print("この削除commitは既に復旧しています。追加のcommitは作成しませんでした。")
        return
    deletion = info.get("deletion_commit", "")
    if info.get("status") != "prepared" or not re.fullmatch(r"[0-9a-f]{40,64}", deletion):
        raise DemoError("完了済みの削除commitを記録から特定できません。")
    if head() != deletion:
        raise DemoError("削除commit以後にHEADが進んでいます。他のcommitをrevertしないよう停止しました。")
    if sha((ROOT / TARGET).read_bytes()) != info.get("during_sha256") or not only_target_changed(deletion):
        raise DemoError("記録した削除内容と現在のファイルが一致しません。")
    if git("rev-parse", "HEAD^").stdout.strip() != info.get("base_commit"):
        raise DemoError("削除commitの親が開始時点と一致しません。")
    git("revert", "--no-edit", deletion)
    if (ROOT / TARGET).read_bytes() != before:
        raise DemoError("revert後のagent.pyが開始時点と一致しません。git status を確認してください。")
    info.update(status="restored", restored_commit=head(), restored_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    save_state(info)
    print(f"記録した削除commitをrevertし、agent.pyを開始時点と同じ内容へ復旧しました: {info['restored_commit'][:12]}")
    print("次: git push origin lec08-gate-test")
    print("Actionsの段階1成功を確認し、確認用PRをマージせずに閉じてください。")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "restore"))
    args = parser.parse_args(argv)
    try:
        prepare() if args.action == "prepare" else restore()
    except (DemoError, OSError, ValueError) as exc:
        print(f"停止: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
