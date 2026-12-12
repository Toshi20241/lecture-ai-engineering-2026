"""Run exercise and implementation checks, restoring the exact original prompt."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVIDENCE = ROOT / "lectures/08/evidence"
BACKUP = ROOT / ".cache/mlflow/lec08-prompt-backup"
LINE = "- 根拠ごとに「第N回・PDF p.N」を付ける。資料に記載された例・誤答・過去の仕様を区別する。"


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def run_tests():
    proc = subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=ROOT,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    print(proc.stdout, end="", flush=True)
    lines = proc.stdout.strip().splitlines()
    summary = lines[-1] if lines else "出力なし"
    count = re.search(r"\b(\d+) passed\b", proc.stdout)
    write_json(EVIDENCE / "tests.json", {
        "exit_code": proc.returncode, "summary": summary,
        "executed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "environment": f"Python {sys.version.split()[0]}",
        "cases_passed": int(count.group(1)) if count else 0,
        "source": "受講者が実行した環境（Codespaces等）",
    })
    return proc.returncode


def report(require_complete=False):
    from scripts.lec08_report import main as report_main
    args = ["--evidence-dir", str(EVIDENCE), "--output", str(ROOT / "lectures/08/answer.md"),
            "--project-root", str(ROOT)]
    if require_complete:
        args += ["--require-complete"]
    return report_main(args)


def run_one(step, repeat=1):
    return subprocess.run([sys.executable, "-m", "scripts.lec08_capture", "--step", step,
                           "--output", str(EVIDENCE / f"{step}.json"), "--repeat", str(repeat)],
                          cwd=ROOT).returncode


def restore_agent():
    manifest = BACKUP / "manifest.json"
    if not manifest.exists():
        print("復旧が必要な一時変更はありません。")
        return
    info = json.loads(manifest.read_text(encoding="utf-8"))
    target = ROOT / "app/agent.py"
    before = (BACKUP / "agent.before.py").read_bytes()
    current = target.read_bytes()
    if digest(before) != info["before_sha"]:
        raise RuntimeError("バックアップの整合性を確認できません。ファイルを保護して停止しました。")
    if digest(current) == info["during_sha"]:
        target.write_bytes(before)
    elif digest(current) != info["before_sha"]:
        raise RuntimeError(f"実行中にagent.pyが別途変更されています。バックアップを残しました: {BACKUP}")
    manifest.unlink()
    print("出典の指示を含むagent.pyを、実行開始時と同じバイト列に復旧しました。")


def run_removed_instruction():
    target = ROOT / "app/agent.py"
    before = target.read_bytes()
    text = before.decode("utf-8")
    lines = text.splitlines(keepends=True)
    indices = [i for i, line in enumerate(lines) if line.rstrip("\r\n") == LINE]
    if len(indices) != 1:
        raise RuntimeError("指定の出典指示1行を一意に特定できません。agent.pyを変更せず停止しました。")
    during = "".join(line for i, line in enumerate(lines) if i != indices[0]).encode("utf-8")
    BACKUP.mkdir(parents=True, exist_ok=True)
    (BACKUP / "agent.before.py").write_bytes(before)
    write_json(BACKUP / "manifest.json", {"before_sha": digest(before), "during_sha": digest(during)})
    try:
        target.write_bytes(during)
        return run_one("step2")
    finally:
        restore_agent()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=["all", "implementation"], default="all")
    parser.add_argument("--repeat", type=int, default=3, help="実装後の同条件での反復回数（既定3）")
    parser.add_argument("--restore-agent", action="store_true")
    args = parser.parse_args(argv)
    if args.restore_agent:
        restore_agent()
        return 0
    if args.repeat < 1 or args.repeat > 10:
        parser.error("--repeat は1〜10です")
    if (BACKUP / "manifest.json").exists():
        print("前回の一時変更が残っています。先に python -m scripts.lec08_run --restore-agent を実行してください。")
        return 2
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    # Preserve earlier report and prior run evidence, including failures.
    archive = ROOT / ".cache/mlflow/lec08-history" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    archive.mkdir(parents=True, exist_ok=True)
    answer = ROOT / "lectures/08/answer.md"
    if answer.exists():
        shutil.copy2(answer, archive / "answer.md")
    for old in EVIDENCE.glob("*.json"):
        shutil.copy2(old, archive / old.name)
    if args.only == "all":
        for key in ("step1", "step2", "step3", "implementation"):
            (EVIDENCE / f"{key}.json").unlink(missing_ok=True)
    else:
        (EVIDENCE / "implementation.json").unlink(missing_ok=True)
    if run_tests():
        report()
        return 1
    if not os.environ.get("GEMINI_API_KEY"):
        report()
        print("GEMINI_API_KEYが未設定です。Codespaces secretを登録し、Codespacesを再起動して同じコマンドを実行してください。キー自体をチャットやファイルに貼る必要はありません。")
        return 2
    try:
        import mlflow  # noqa: F401
    except ImportError:
        report()
        print("uv run --with mlflow==3.18.0 python -m scripts.lec08_run で実行してください。")
        return 2
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    os.environ["PYDANTIC_AI_NO_BANNER"] = "1"
    os.environ["MLFLOW_DISABLE_AGENT_HINT"] = "1"
    try:
        if args.only == "all":
            if run_one("step1") != 0:
                report()
                print("変更前のゲートが合格していないため、出典指示の削除へ進まず停止しました。証拠JSONを確認してください。")
                return 1
            changed_code = run_removed_instruction()
            # Always measure the restored prompt, even if the negative case errored.
            restored_code = run_one("step3")
            if changed_code != 1 or restored_code != 0:
                report()
                print("教材の『品質退行で失敗→復旧成功』がそろっていません。記録は実測のまま保存しました。")
                return 1
        code = run_one("implementation", args.repeat)
        completeness = report(require_complete=True)
        if code == 0 and completeness == 0:
            print("演習・実装の実行記録がそろいました。lectures/08/answer.md を読み、内容を自分でも確認してください。")
        return code or completeness
    except KeyboardInterrupt:
        report()
        print("実行を中断しました。未完了の結果は合格として記載していません。")
        return 130
    except Exception as exc:
        report()
        print(f"停止しました: {type(exc).__name__}: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
