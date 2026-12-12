"""第8回の発展課題について、実際の GitHub Actions から証拠を集める。

GitHub に対する操作は GET のみ。PR の作成・変更・マージ、secret の取得は行わない。
実行例:
  python -m scripts.lec08_ci_collect --failed-run URL --passed-run URL --pr URL

GitHub CLI (gh) がログイン済みであること。API キーはこのスクリプトに渡さない。
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlparse


class EvidenceError(RuntimeError):
    """確認できない条件がある。合格の証拠は作成しない。"""


@dataclass(frozen=True)
class RunRef:
    run_id: int
    attempt: int | None = None


def command(args: list[str]) -> str:
    """シェルを介さず実行。認証情報やコマンドの生のエラーを表示しない。"""
    try:
        proc = subprocess.run(args, text=True, encoding="utf-8", errors="replace",
                              capture_output=True, check=False, timeout=90)
    except FileNotFoundError as exc:
        raise EvidenceError(f"{args[0]} がありません。GitHub Codespaces で実行してください。") from exc
    except subprocess.TimeoutExpired as exc:
        raise EvidenceError("GitHub への確認が時間切れになりました。接続を確認して再実行してください。") from exc
    if proc.returncode:
        if args[:2] == ["gh", "api"]:
            raise EvidenceError("GitHub の情報を読めません。gh auth status と対象URL・閲覧権限を確認してください。")
        raise EvidenceError("Git リポジトリの origin を確認できません。自分の fork のフォルダで実行してください。")
    return proc.stdout


def api(path: str) -> dict | list:
    raw = command(["gh", "api", "--method", "GET", "--hostname", "github.com", path])
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise EvidenceError("GitHub API の応答を読めませんでした。合格の証拠は作成していません。") from exc


def paginated(path: str, key: str | None = None) -> list:
    result = []
    separator = "&" if "?" in path else "?"
    for page in range(1, 101):
        payload = api(f"{path}{separator}per_page=100&page={page}")
        rows = payload.get(key, []) if key and isinstance(payload, dict) else payload
        if not isinstance(rows, list):
            raise EvidenceError("GitHub の一覧データの形式が想定と異なります。")
        result.extend(rows)
        if len(rows) < 100:
            return result
    raise EvidenceError("確認対象が多すぎます。第8回の確認用PRを指定してください。")


def repository_name(value: str) -> str:
    """origin の URL / owner/repository を、資格情報を表示せずに処理する。"""
    value = value.strip()
    if value.startswith("git@github.com:"):
        value = value.removeprefix("git@github.com:")
    elif "://" in value:
        parsed = urlparse(value)
        if parsed.hostname != "github.com" or parsed.scheme not in ("https", "ssh"):
            raise EvidenceError("github.com の自分の fork を指定してください。")
        value = parsed.path.strip("/")
    value = value.removesuffix(".git").strip("/")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", value):
        raise EvidenceError("リポジトリ名は OWNER/REPOSITORY の形で指定してください。")
    return value


def parse_run(value: str, repository: str) -> RunRef:
    if value.isdigit():
        return RunRef(int(value))
    parsed = urlparse(value)
    match = re.fullmatch(r"/([^/]+/[^/]+)/actions/runs/(\d+)(?:/attempts/(\d+))?/?", parsed.path)
    if parsed.scheme != "https" or parsed.hostname != "github.com" or not match:
        raise EvidenceError("Actions run のURLまたは数字の run ID を指定してください。")
    if match[1].casefold() != repository.casefold():
        raise EvidenceError("Actions run が自分の fork と異なるリポジトリのものです。")
    return RunRef(int(match[2]), int(match[3]) if match[3] else None)


def parse_pr(value: str, repository: str) -> int:
    if value.isdigit():
        return int(value)
    parsed = urlparse(value)
    match = re.fullmatch(r"/([^/]+/[^/]+)/pull/(\d+)/?", parsed.path)
    if parsed.scheme != "https" or parsed.hostname != "github.com" or not match:
        raise EvidenceError("確認用PRのURLまたは数字の PR 番号を指定してください。")
    if match[1].casefold() != repository.casefold():
        raise EvidenceError("確認用PRが自分の fork と異なるリポジトリのものです。")
    return int(match[2])


def check_owner(repo: dict, user: dict, repository: str) -> None:
    if not user.get("login"):
        raise EvidenceError("GitHub のログインを確認できません。gh auth status を確認してください。")
    if repo.get("full_name", "").casefold() != repository.casefold():
        raise EvidenceError("指定リポジトリの識別情報が一致しません。")
    if repo.get("owner", {}).get("login", "").casefold() != user["login"].casefold():
        raise EvidenceError("現在の GitHub アカウントが所有する fork を指定してください。")
    if not repo.get("fork"):
        raise EvidenceError("指定リポジトリが fork と確認できません。講座の自分の fork を指定してください。")


def check_pr(pr: dict, repository: str) -> None:
    for side, expected_ref in (("base", "lec08"), ("head", "lec08-gate-test")):
        item = pr.get(side, {})
        if (item.get("repo") or {}).get("full_name", "").casefold() != repository.casefold():
            raise EvidenceError("PR の送り先と送り元は、どちらも自分の同じ fork である必要があります。")
        if item.get("ref") != expected_ref:
            raise EvidenceError("確認用PRは lec08-gate-test → lec08 を指定してください。")
    if pr.get("state") != "closed" or pr.get("merged") or pr.get("merged_at"):
        raise EvidenceError("確認用PRをマージせずに閉じてから、このコマンドを実行してください。")


def source_commit(run: dict, commits: list[dict], repository: str) -> str:
    """PRのHEAD SHAと、一時的なPR merge SHAの両方を扱う。"""
    known = {c.get("sha") for c in commits}
    sha = run.get("head_sha", "")
    if sha in known:
        return sha
    if not re.fullmatch(r"[0-9a-fA-F]{40,64}", sha):
        raise EvidenceError("Actions run のコミットを特定できません。")
    commit = api(f"repos/{repository}/commits/{sha}")
    parents = commit.get("parents", []) if isinstance(commit, dict) else []
    # pull_request の検査用 merge commit は第2親がPRのHEAD。
    if len(parents) == 2 and parents[1].get("sha") in known:
        return parents[1]["sha"]
    raise EvidenceError("Actions run のコミットが指定PRの履歴に見つかりません。別のrunやforce-pushを確認してください。")


def check_run(run: dict, repository: str, pr: dict) -> None:
    if run.get("event") != "pull_request":
        raise EvidenceError("PRで自動実行されたrunを指定してください。手動実行のrunでは確認できません。")
    if run.get("status") != "completed":
        raise EvidenceError("Actions がまだ終了していません。終了後に実行してください。")
    if run.get("head_branch") != "lec08-gate-test":
        raise EvidenceError("Actions run のブランチが lec08-gate-test ではありません。")
    if run.get("path", "").split("@", 1)[0] != ".github/workflows/gate.yml":
        raise EvidenceError("第8回の .github/workflows/gate.yml の実行結果を指定してください。")
    if (run.get("repository") or {}).get("full_name", "").casefold() != repository.casefold():
        raise EvidenceError("Actions run のリポジトリが一致しません。")
    linked = run.get("pull_requests", [])
    # GitHub が pull_requests を空にする場合はコミット照合で補う。
    if linked and not any(p.get("number") == pr.get("number") for p in linked):
        raise EvidenceError("Actions run が別のPRに結び付いています。")


def gate_job(jobs: list[dict]) -> tuple[dict, dict, dict]:
    candidates = []
    for job in jobs:
        zero = [s for s in job.get("steps", []) if s.get("name", "").startswith("段階0（")]
        one = [s for s in job.get("steps", []) if s.get("name", "").startswith("段階1（")]
        if len(zero) == len(one) == 1:
            candidates.append((job, zero[0], one[0]))
    if len(candidates) != 1:
        raise EvidenceError("段階0と段階1を含む品質ゲートのjobを一意に特定できません。")
    return candidates[0]


def inspect_run(run: dict, jobs: list[dict], logs: str, *, failed: bool) -> dict:
    job, zero, one = gate_job(jobs)
    expected = "failure" if failed else "success"
    if zero.get("conclusion") != "success" or zero.get("status") != "completed":
        raise EvidenceError("段階0のテストが成功したrunを指定してください。")
    if one.get("status") != "completed" or one.get("conclusion") != expected:
        raise EvidenceError("段階1の実行結果が指定と異なります。APIキー未登録による skipped は合格に数えません。")
    if run.get("conclusion") != expected or job.get("conclusion") != expected:
        raise EvidenceError("run・job・段階1の結果が一致しません。")
    if not re.search(r"\[段階1\].*退行ケース", logs):
        raise EvidenceError("実際に退行ケースを実行したログを確認できません。")
    pattern = (r"\[判定\]\s*不合格：退行ケースのうち\s*\d+\s*件が不合格"
               if failed else r"\[判定\]\s*合格：退行ケースはすべて合格しました")
    matched = re.search(pattern, logs)
    if not matched:
        raise EvidenceError("品質判定のログを確認できません。API障害やセットアップ失敗を品質退行とは記録しません。")
    citation_failure = bool(re.search(r"(?:出典|根拠の回)\s*✗", logs))
    if failed and not citation_failure:
        raise EvidenceError("失敗runで出典または根拠の回のルールが落ちた記録を確認できません。")
    return {
        "run_id": run["id"], "run_attempt": run.get("run_attempt", 1),
        "head_sha": run.get("head_sha"), "created_at": run.get("created_at"),
        "job_id": job["id"], "job_name": job.get("name"),
        "conclusion": run["conclusion"], "stage0": zero["conclusion"],
        "stage1": one["conclusion"], "gate_log_match": matched.group(0),
        "citation_failure_observed": citation_failure if failed else None,
    }


def fetch_run(repository: str, ref: RunRef) -> tuple[dict, list[dict], str]:
    endpoint = f"repos/{repository}/actions/runs/{ref.run_id}"
    if ref.attempt:
        endpoint += f"/attempts/{ref.attempt}"
    run = api(endpoint)
    if not isinstance(run, dict):
        raise EvidenceError("Actions run の応答形式が想定と異なります。")
    attempt = ref.attempt or run.get("run_attempt", 1)
    # attemptを固定して取得し、過去の失敗と再実行結果を混ぜない。
    jobs = paginated(f"repos/{repository}/actions/runs/{ref.run_id}/attempts/{attempt}/jobs", "jobs")
    job, _, _ = gate_job(jobs)
    logs = command(["gh", "api", "--method", "GET", "--hostname", "github.com",
                    f"repos/{repository}/actions/jobs/{job['id']}/logs"])
    return run, jobs, logs


def collect(repository: str, failed_ref: RunRef, passed_ref: RunRef, pr_number: int) -> dict:
    user = api("user")
    repo = api(f"repos/{repository}")
    if not isinstance(user, dict) or not isinstance(repo, dict):
        raise EvidenceError("GitHub アカウントまたはリポジトリの情報を確認できません。")
    check_owner(repo, user, repository)
    pr = api(f"repos/{repository}/pulls/{pr_number}")
    if not isinstance(pr, dict):
        raise EvidenceError("PR の情報を確認できません。")
    check_pr(pr, repository)
    commits = paginated(f"repos/{repository}/pulls/{pr_number}/commits")
    bad, bad_jobs, bad_logs = fetch_run(repository, failed_ref)
    good, good_jobs, good_logs = fetch_run(repository, passed_ref)
    check_run(bad, repository, pr)
    check_run(good, repository, pr)
    bad_commit = source_commit(bad, commits, repository)
    good_commit = source_commit(good, commits, repository)
    history = [c.get("sha") for c in commits]
    if history.index(bad_commit) >= history.index(good_commit):
        raise EvidenceError("失敗時のコミットより後の、復旧コミットのrunを指定してください。")
    if not bad.get("created_at") or not good.get("created_at") or bad["created_at"] >= good["created_at"]:
        raise EvidenceError("失敗run → 復旧run の実行順を確認できません。")
    bad_summary = inspect_run(bad, bad_jobs, bad_logs, failed=True)
    good_summary = inspect_run(good, good_jobs, good_logs, failed=False)
    bad_summary["source_head_sha"] = bad_commit
    good_summary["source_head_sha"] = good_commit
    def run_url(run: dict) -> str:
        return f"https://github.com/{repository}/actions/runs/{run['id']}/attempts/{run.get('run_attempt', 1)}"
    return {
        "schema_version": "lec08-ci-v1",
        "collected_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "GitHub API via gh; read-only verification",
        "repository": repository, "authenticated_user": user["login"],
        "failed_run_url": run_url(bad), "passed_run_url": run_url(good),
        "failed_stage0_passed": True, "failed_stage1_failed": True,
        "restored_stage1_passed": True, "restored_exit_code": 0,
        "restored_exit_code_source": "Actions の段階1ステップが success。終了コードの数値表示を直接採取したものではない。",
        "test_pr_url": f"https://github.com/{repository}/pull/{pr_number}",
        "test_pr_closed_without_merge": True,
        "test_pr": {"number": pr_number, "base": "lec08", "head": "lec08-gate-test",
                    "state": pr["state"], "merged": False, "closed_at": pr.get("closed_at")},
        "failed_run": bad_summary, "passed_run": good_summary,
        "limitations": "必須ステータスチェックや CODEOWNERS の保護設定は、この記録では確認していない。",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="第8回の失敗・復旧PRの実行証拠をGitHubから読み取る")
    parser.add_argument("--failed-run", required=True, help="失敗runのURLまたはID（attemptのURLも可）")
    parser.add_argument("--passed-run", required=True, help="復旧後のrunのURLまたはID")
    parser.add_argument("--pr", required=True, help="マージせず閉じた確認用PRのURLまたは番号")
    parser.add_argument("--repo", help="OWNER/REPOSITORY（省略時はgit remote origin）")
    parser.add_argument("--output", type=Path, default=Path("lectures/08/evidence/ci_evidence.json"))
    args = parser.parse_args(argv)
    try:
        repo = repository_name(args.repo or command(["git", "remote", "get-url", "origin"]))
        evidence = collect(repo, parse_run(args.failed_run, repo), parse_run(args.passed_run, repo), parse_pr(args.pr, repo))
        args.output.parent.mkdir(parents=True, exist_ok=True)
        temp = args.output.with_suffix(args.output.suffix + ".tmp")
        temp.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(args.output)
    except (EvidenceError, OSError) as exc:
        print(f"確認未完了: {exc}", file=sys.stderr)
        return 2
    print("段階0成功 → 出典ルールの失敗 → 復旧後の段階1成功を、同じ確認用PRで検証しました。")
    print(f"証拠を保存しました: {args.output}")
    print("提出文の更新: python -m scripts.lec08_report --evidence-dir lectures/08/evidence --output lectures/08/answer.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
