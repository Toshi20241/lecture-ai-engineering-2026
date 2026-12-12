"""Run the real gate and export only evidence from that exact MLflow run."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def clean(value):
    """Never persist an API key if it occurs in an upstream error."""
    if isinstance(value, str):
        key = os.environ.get("GEMINI_API_KEY")
        return value.replace(key, "[API_KEY_REDACTED]") if key else value
    if isinstance(value, list):
        return [clean(v) for v in value]
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}
    return value


def capture(step: str, output: Path, repeat: int = 1) -> int:
    from mlflow import MlflowClient
    from app import gate

    measured = datetime.now(timezone.utc).isoformat(timespec="seconds")
    name = f"lec08-{step}-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:8]}"
    config = gate.load_gate_config()
    config["case_ids"] = [c["id"] for c in gate.load_cases(config)]
    evidence = {
        "schema_version": 1, "step": step, "run_name": name,
        "measured_at": measured, "repeat": repeat, "config": config,
        "source": "Codespaces or user execution environment; real API gate",
        "gate_sha": hashlib.sha256((ROOT / "app/gate.py").read_bytes()).hexdigest(),
        "agent_sha": hashlib.sha256((ROOT / "app/agent.py").read_bytes()).hexdigest(),
        "fingerprint": {}, "rounds": [], "stage0_passed": None,
        "stage1_completed": False,
    }
    env = {**os.environ, "PYDANTIC_AI_NO_BANNER": "1", "MLFLOW_DISABLE_AGENT_HINT": "1"}
    proc = subprocess.run(
        [sys.executable, "-m", "app.gate", "--repeat", str(repeat), "--name", name],
        cwd=ROOT, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    log = clean(proc.stdout)
    print(log, end="", flush=True)
    evidence["exit_code"] = proc.returncode
    output.parent.mkdir(parents=True, exist_ok=True)
    # Logs stay in the ignored MLflow directory; selected evidence is committed.
    log_dir = ROOT / ".cache/mlflow/lec08-logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / f"{name}.log").write_text(log, encoding="utf-8")
    evidence["log_file"] = str((log_dir / f"{name}.log").relative_to(ROOT))
    try:
        client = MlflowClient(tracking_uri=f"sqlite:///{gate.MLFLOW_DIR / 'mlflow.db'}")
        experiment = client.get_experiment_by_name(gate.EXPERIMENT)
        matches = client.search_runs(
            [experiment.experiment_id], filter_string=f"tags.mlflow.runName = '{name}'", max_results=2,
        ) if experiment else []
        if len(matches) != 1:
            raise RuntimeError("今回の実行に一意に対応するMLflow runを取得できませんでした")
        run = matches[0]
        evidence.update(run_id=run.info.run_id, params=dict(run.data.params),
                        metrics=dict(run.data.metrics), tags=dict(run.data.tags))
        stopped = run.data.tags.get("stopped_at")
        evidence["stage0_passed"] = True if stopped == "stage1" else (False if stopped == "stage0" and run.data.tags.get("gate") == "fail" else None)
        artifacts = {a.path for a in client.list_artifacts(run.info.run_id)}
        if "gate_result.json" in artifacts:
            with tempfile.TemporaryDirectory() as tmp:
                path = client.download_artifacts(run.info.run_id, "gate_result.json", tmp)
                payload = json.loads(Path(path).read_text(encoding="utf-8"))
            evidence.update(fingerprint=payload["fingerprint"], rounds=payload["rounds"])
            evidence["stage1_completed"] = stopped == "stage1" and run.data.tags.get("gate") in ("pass", "fail")
        if not evidence["stage1_completed"]:
            evidence["error"] = "段階1が完了していません。実行ログを確認してください。"
        # Read existing traces. Store page identifiers, not entire lecture passages.
        traces = []
        try:
            for trace in client.search_traces(experiment_ids=[experiment.experiment_id], run_id=run.info.run_id, max_results=100):
                spans = []
                for span in trace.data.spans:
                    if "search_materials" not in span.name:
                        continue
                    outputs = span.outputs
                    if isinstance(outputs, str):
                        try:
                            outputs = json.loads(outputs)
                        except ValueError:
                            outputs = {}
                    if not isinstance(outputs, dict):
                        outputs = {}
                    hits = outputs.get("results", [])
                    spans.append({"name": span.name, "outputs": {
                        "results": [{"lecture": h.get("lecture"), "page": h.get("page")}
                                    for h in hits if isinstance(h, dict)],
                        "has_error": bool(outputs.get("error")),
                    }})
                if spans:
                    traces.append({"trace_id": trace.trace_id, "search_spans": spans})
            evidence["traces"] = traces
        except Exception as exc:
            evidence["trace_export_status"] = f"未取得: {type(exc).__name__}"
    except Exception as exc:
        evidence["error"] = f"実行記録の取得未完了: {type(exc).__name__}: {exc}"
    output.write_text(json.dumps(clean(evidence), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"証拠を保存: {output.relative_to(ROOT) if output.is_relative_to(ROOT) else output}")
    return proc.returncode if proc.returncode else (0 if evidence["stage1_completed"] else 2)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step", required=True, choices=["step1", "step2", "step3", "implementation"])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeat", type=int, default=1)
    args = parser.parse_args(argv)
    if args.repeat < 1:
        parser.error("--repeat は1以上です")
    return capture(args.step, args.output.resolve(), args.repeat)


if __name__ == "__main__":
    raise SystemExit(main())
