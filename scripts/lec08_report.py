#!/usr/bin/env python3
"""Render the lecture 08 answer from recorded evidence, without inventing runs.

Only the Python standard library is required. The runner supplies step1.json,
step2.json, step3.json and implementation.json, each containing the official
gate_result.json fields (fingerprint and rounds), plus run_id, exit_code,
stage0_passed, stage1_completed and measured_at. Missing evidence stays visible.

Usage:
    python scripts/lec08_report.py --evidence-dir lectures/08/evidence \
        --output lectures/08/answer.md
    python scripts/lec08_report.py --evidence-dir lectures/08/evidence \
        --output lectures/08/answer.md --require-complete
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
from pathlib import Path
from typing import Any

STEPS = (
    ("step1", "STEP 1：変更前"),
    ("step2", "STEP 2：出典の指示を削除"),
    ("step3", "STEP 3：指示を復旧"),
    ("implementation", "宿題：ページ照合ルールを追加"),
)
CASE_IDS = {"lec01-5steps", "lec02-lora", "lec03-loop"}
CHECKS = {
    "citation": "出典",
    "searched": "検索",
    "no_search_error": "検索エラーなし",
    "expected_lecture": "根拠の回",
    "citation_pages": "出典のページ",
}
CONDITIONS = (
    "model", "instructions_sha", "tools_sha", "index_sha",
    "embedding_model", "rag_top_k", "eval_set", "eval_set_sha", "judge",
    "judge_rules_version", "judge_rules_sha",
)


def cell(value: Any) -> str:
    """Keep evidence values from breaking Markdown tables."""
    if value is None or value == "":
        return "未記録"
    return str(value).replace("|", "\\|").replace("\n", " / ").replace("\r", " ")


def load_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        return {"_read_error": type(exc).__name__}
    return data if isinstance(data, dict) else {"_read_error": "JSON object required"}


def cases(data: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not data or not isinstance(data.get("rounds"), list):
        return []
    return [r for one_round in data["rounds"] if isinstance(one_round, list)
            for r in one_round if isinstance(r, dict)]


def records_complete(data: dict[str, Any] | None) -> bool:
    """Do not let an empty round, missing case or inconsistent verdict pass."""
    if not data or data.get("_read_error") or data.get("error"):
        return False
    if data.get("stage1_completed") is not True:
        return False
    rounds = data.get("rounds")
    if not isinstance(rounds, list) or not rounds:
        return False
    config = data.get("config") if isinstance(data.get("config"), dict) else {}
    case_ids = config.get("case_ids", CASE_IDS)
    if not isinstance(case_ids, (list, tuple, set)) or not case_ids or not all(isinstance(item, str) for item in case_ids):
        return False
    expected_ids = set(case_ids)
    if not CASE_IDS.issubset(expected_ids):
        return False
    repeat = data.get("repeat", config.get("repeat", len(rounds)))
    if not isinstance(repeat, int) or repeat < 1 or len(rounds) != repeat:
        return False
    for one_round in rounds:
        if not isinstance(one_round, list) or len(one_round) != len(expected_ids):
            return False
        if not all(isinstance(r, dict) for r in one_round):
            return False
        if {r.get("id") for r in one_round} != expected_ids:
            return False
        for row in one_round:
            checks = row.get("checks")
            if not isinstance(checks, dict) or not set(CHECKS).issubset(checks):
                return False
            if not all(type(v) is bool for v in checks.values()):
                return False
            if type(row.get("passed")) is not bool or row["passed"] != all(checks.values()):
                return False
    return True


def confirmed(data: dict[str, Any] | None) -> bool:
    if not records_complete(data):
        return False
    if data.get("stage0_passed") is not True:
        return False
    expected_exit = 0 if all(r["passed"] for r in cases(data)) else 1
    return type(data.get("exit_code")) is int and data["exit_code"] == expected_exit


def status(data: dict[str, Any] | None) -> str:
    if data is None:
        return "未実行（証拠ファイルなし）"
    if data.get("_read_error"):
        return "未確認（証拠JSONを読めない）"
    if data.get("stage0_passed") is False:
        return "段階0で不合格・段階1未完了"
    if data.get("error") or data.get("exit_code") not in (None, 0, 1):
        return "実行エラー・品質判定未完了"
    if not records_complete(data):
        return "段階1未完了／記録不足"
    if not confirmed(data):
        return "段階1結果あり・終了コード等の確認不足"
    return "合格" if all(r["passed"] for r in cases(data)) else "不合格（段階1）"


def ratio(data: dict[str, Any] | None, key: str | None = None) -> str:
    rows = cases(data)
    if not rows or not records_complete(data):
        return "未確認"
    values = [r["passed"] if key is None else r["checks"].get(key) for r in rows]
    if not all(type(v) is bool for v in values):
        return "未記録"
    return f"{sum(values)}/{len(values)}（{sum(values) / len(values):.2f}）"


def versions(data: dict[str, Any] | None) -> list[str]:
    return sorted({str(r["model_version"]) for r in cases(data) if r.get("model_version")})


def fp(data: dict[str, Any] | None) -> dict[str, Any]:
    value = (data or {}).get("fingerprint")
    return value if isinstance(value, dict) else {}


def stage0(data: dict[str, Any] | None) -> str:
    value = (data or {}).get("stage0_passed")
    return "合格" if value is True else "不合格" if value is False else "未確認"


def collected_pages(data: dict[str, Any] | None) -> list[str]:
    """Show only actual recorded page pairs; do not derive a trace from them."""
    lines = []
    for index, row in enumerate(cases(data), 1):
        pages = row.get("retrieved")
        valid = [p for p in pages if isinstance(p, (list, tuple)) and len(p) == 2
                 and all(type(n) is int for n in p)] if isinstance(pages, list) else []
        text = ", ".join(f"第{n}回 p.{p}" for n, p in valid) or "取得ページの記録なし"
        checks = row.get("checks", {})
        failed = ", ".join(CHECKS.get(k, k) for k, v in checks.items() if v is False) or "なし"
        lines.append(f"| {index} | {cell(row.get('id'))} | {cell(text)} | {cell(failed)} |")
    return lines


def cause_analysis(before: dict[str, Any] | None,
                   changed: dict[str, Any] | None) -> list[str]:
    if not (confirmed(before) and confirmed(changed)):
        return ["STEP 1・2 の両方の完了記録がそろっていないため、変更前後の因果関係は未確認です。"]
    bfp, cfp = fp(before), fp(changed)
    missing = [k for k in CONDITIONS if k not in bfp or k not in cfp]
    differences = [k for k in CONDITIONS if k in bfp and k in cfp and bfp[k] != cfp[k]]
    result = ["比較した条件の差分：" + ("、".join(f"`{k}`" for k in differences) or "差分なし") + "。"]
    if missing:
        result.append("未記録の条件：" + "、".join(f"`{k}`" for k in missing) + "。")
    bver, cver = versions(before), versions(changed)
    stable_versions = bool(bver) and bver == cver
    if not stable_versions:
        result.append("APIが返したモデル版が一致していることを確認できないため、提供側の変化も切り分けきれていません。")
    failed_citation = [r for r in cases(changed) if r["checks"].get("citation") is False]
    retrieval_ok = bool(failed_citation) and all(
        r["checks"].get("searched") is True and r["checks"].get("no_search_error") is True
        and bool(r.get("retrieved")) for r in failed_citation)
    if retrieval_ok:
        result.append("出典ルールが不合格になったケースでも、保存された取得ページの記録があり、検索呼出しと検索エラーなしのルールは合格でした。")
    baseline_pass = all(r["passed"] for r in cases(before))
    if not missing and differences == ["instructions_sha"] and stable_versions and retrieval_ok and baseline_pass:
        result.append("確認できた条件では指示ハッシュだけが変わり、検索結果を取得できた状態で出典の形式が失われています。出典指示を削除した影響が回答生成側に現れた、という説明と整合します。1回の比較だけで、他の揺れの影響まで完全に排除したとは考えていません。")
    elif not any(not r["passed"] for r in cases(changed)):
        result.append("今回の STEP 2 は合格しており、教材で例示された品質低下をこの実行では再現していません。失敗したという結果には置き換えていません。")
    else:
        result.append("今回の記録だけでは、失敗を出典指示の削除だけに帰属させる条件がそろっていません。上記の差分と各ケースの不合格ルールを確認します。")
    return result


def test_description(data: dict[str, Any] | None) -> str:
    if data is None:
        return "単体テスト：実行記録がありません。"
    if data.get("_read_error"):
        return "単体テスト：記録を読み取れないため未確認です。"
    source = str(data.get("source", "実行場所未記録"))
    location = "AIが準備に使った環境" if "assistant" in source.lower() else source
    passed = data.get("cases_passed")
    count = f"、合格 {passed} 件" if type(passed) is int else ""
    verdict = "成功" if data.get("exit_code") == 0 else "未完了または失敗"
    suffix = "この記録は受講者のCodespacesでの実API検証とは別です。" if "assistant" in source.lower() else "実APIによる段階1の成否は、上の別の行で判定します。"
    return (f"単体テスト：{location}で{verdict}{count}。"
            f"実行日時：{cell(data.get('executed_at'))}。"
            f"結果：{cell(data.get('summary'))}。{suffix}")


def ci_complete(data: dict[str, Any] | None) -> bool:
    return bool(data and not data.get("_read_error") and
                data.get("failed_run_url") and data.get("passed_run_url") and
                data.get("test_pr_url") and data.get("failed_stage0_passed") is True and
                data.get("failed_stage1_failed") is True and data.get("restored_stage1_passed") is True and
                data.get("restored_exit_code") == 0 and data.get("test_pr_closed_without_merge") is True)


def implementation_check(data: dict[str, Any] | None) -> bool:
    return confirmed(data) and all(
        r["passed"] is True and r["checks"].get("citation_pages") is True
        for r in cases(data)
    )


def render(evidence_dir: Path, project_root: Path) -> tuple[str, bool]:
    data = {key: load_json(evidence_dir / f"{key}.json") for key, _ in STEPS}
    tests = load_json(evidence_dir / "tests.json")
    ci = load_json(evidence_dir / "ci_evidence.json")
    gate_hashes = [(data[key] or {}).get("gate_sha") for key, _ in STEPS]
    restored_hashes = [(data[key] or {}).get("agent_sha") for key in ("step1", "step3", "implementation")]
    same_sources = (all(isinstance(v, str) and v for v in gate_hashes + restored_hashes)
                    and len(set(gate_hashes)) == 1 and len(set(restored_hashes)) == 1)
    complete = (all(confirmed(data[key]) for key in ("step1", "step2", "step3"))
                and all(all(r["passed"] for r in cases(data[key])) for key in ("step1", "step3"))
                and bool(data["step2"]) and any(not r["passed"] for r in cases(data["step2"]))
                and implementation_check(data["implementation"])
                and all((data[key] or {}).get("run_id") for key, _ in STEPS)
                and same_sources)
    lines = ["# 第8回 解答", "", "## 演習", ""]
    if not complete:
        lines += ["> 実行記録が未完了の項目があります。未確認の箇所は合格として記載していません。", ""]
    lines += ["演習も、出典ページ照合を追加した同じ5ルールのゲートで実施する構成です。STEP 2では出典の指示1行だけを削除し、STEP 3で元に戻します。配布された講師ベースラインは4ルールのため、追加後の合格率を単純に比較しません。出典付与率などの共通指標は、モデルや評価セットの条件も確認して比較します。", "",
              "### STEP 1〜3 の判定", "",
              "| 実行 | 段階0 | 段階1の判定 | 退行ケース合格率 | 出典付与率 | 終了コード |",
              "|---|---|---|---|---|---|"]
    for key, name in STEPS[:3]:
        d = data[key]
        lines.append(f"| {name} | {stage0(d)} | {status(d)} | {ratio(d)} | {ratio(d, 'citation')} | {cell((d or {}).get('exit_code'))} |")
    lines += ["", "### run の条件と記録", "",
              "| 項目 | STEP 1 | STEP 2 | STEP 3 |", "|---|---|---|---|"]
    for key in CONDITIONS:
        lines.append("| `" + key + "` | " + " | ".join(cell(fp(data[s]).get(key)) for s in ("step1", "step2", "step3")) + " |")
    for field, label in (("gate_sha", "ゲートコードのSHA"), ("run_id", "MLflow run ID"), ("run_name", "run名"), ("measured_at", "実行日時")):
        lines.append("| " + label + " | " + " | ".join(cell((data[s] or {}).get(field)) for s in ("step1", "step2", "step3")) + " |")
    lines.append("| APIが返したモデル版 | " + " | ".join(cell(", ".join(versions(data[s]))) for s in ("step1", "step2", "step3")) + " |")
    lines += ["", "### STEP 2 で分かったこと", ""]
    lines += ["- " + item for item in cause_analysis(data["step1"], data["step2"])]
    pages = collected_pages(data["step2"])
    if pages:
        lines += ["", "以下は保存された `gate_result.json` 相当の `retrieved` と `checks` から読み取った内容です。MLflowの検索spanを画面で確認したという記録とは区別しています。", "",
                  "| 通し番号 | ケース | 取得したページ | 不合格ルール |", "|---|---|---|---|"] + pages
    else:
        lines += ["", "検索で取得したページ：記録がありません。"]
    traces = (data["step2"] or {}).get("traces")
    if isinstance(traces, list) and traces:
        trace_ids = [str(t.get("trace_id")) for t in traces if isinstance(t, dict) and t.get("trace_id")]
        lines += ["", "MLflowトレース：" + ("保存されたID " + ", ".join(trace_ids) if trace_ids else "保存データあり・ID未記録") + "。画面でのspan確認は、別途自分で実施します。"]
    else:
        lines += ["", "MLflowトレースのspan確認：未確認。`search_materials` の出力にある `lecture`・`page` と、回答の出典を画面で照合します。"]
    bfp, rfp = fp(data["step1"]), fp(data["step3"])
    if confirmed(data["step1"]) and confirmed(data["step3"]) and bfp.get("instructions_sha") and bfp.get("instructions_sha") == rfp.get("instructions_sha"):
        lines += ["", "STEP 3では指示ハッシュがSTEP 1と一致しました。復旧後の品質判定は上表の実測値のとおりです。"]
    lines += ["", "### 気づき・疑問", "",
              "- TestModelによるテストの成功と、実際のモデルが出典付きで答えることは別の確認です。段階0の成功だけでは品質ゲート全体の成功とは扱えません。",
              "- 指示・モデル・索引・ツール・評価セットの版をそろえて比較します。比較条件が複数変わった場合は、原因を一つに断定しません。",
              "- 3件の退行ケースへの合格は、これらのケースと判定ルールの範囲での確認です。新たに発見した失敗は、評価セットに加えて次回の変更でも検出できるようにします。",
              "", "## 宿題", "", "- 取り組んだレベル：**" + ("実装・発展" if ci_complete(ci) else "実装（発展の設定も準備）") + "**", "",
              "### やったこと", "",
              "`app/gate.py` の `check_answer` に、回答中の出典から取り出したすべての `(回, ページ)` が、検索で得た `retrieved` に含まれるかを確かめる `citation_pages` ルールを追加しました。`CHECK_NAMES` には表示名「出典のページ」を追加しました。複数ページ・複数の出典をまとめて確認し、回の違いも区別します。",
              "", "検証では、取得済みの p.52 は通り、未取得の p.99 は落ちることに加え、複数ページの一部だけが未取得の場合や、同じページ番号でも回が違う場合を確認します。", "",
              "### 結果", "", "- " + test_description(tests)]
    impl = data["implementation"]
    lines += [f"- 追加後の実APIゲート：**{status(impl)}**。退行ケース合格率 {ratio(impl)}、出典付与率 {ratio(impl, 'citation')}、出典ページ照合率 {ratio(impl, 'citation_pages')}。",
              f"- MLflow run ID：{cell((impl or {}).get('run_id'))}。実行日時：{cell((impl or {}).get('measured_at'))}。"]
    if confirmed(impl) and not implementation_check(impl):
        lines.append("- 追加後の全ケース・全ルールの合格は確認できていません。ページ照合以外も含め、不合格になったルールを確認します。")
    if records_complete(impl) and len(impl["rounds"]) > 1:
        lines += ["", "同じ条件で繰り返した各回の結果：", "",
                  "| 回 | 退行ケース合格率 | 出典付与率 | 出典ページ照合率 |", "|---|---|---|---|"]
        for index, one_round in enumerate(impl["rounds"], 1):
            rates = []
            for key in (None, "citation", "citation_pages"):
                values = [r["passed"] if key is None else r["checks"].get(key) for r in one_round]
                rates.append(f"{statistics.mean(values):.2f}" if all(type(v) is bool for v in values) else "未記録")
            lines.append(f"| {index} | " + " | ".join(rates) + " |")
        round_pass = [statistics.mean(r["passed"] for r in one_round) for one_round in impl["rounds"]]
        round_citation = [statistics.mean(r["checks"]["citation"] for r in one_round) for one_round in impl["rounds"]]
        lines += ["", f"回ごとの標本標準偏差：合格率 {statistics.stdev(round_pass):.3f}、出典付与率 {statistics.stdev(round_citation):.3f}。これらは少数回の測定であり、一般的な精度の保証ではありません。"]
    rows = cases(impl)
    latencies = [r.get("latency_sec") for r in rows]
    if records_complete(impl) and latencies and all(type(n) in (int, float) and math.isfinite(n) for n in latencies):
        lines.append(f"- 参考：応答時間は平均 {statistics.mean(latencies):.2f} 秒、中央値 {statistics.median(latencies):.2f} 秒、最大 {max(latencies):.2f} 秒でした。")
    lines += ["", "### 気づき・疑問", "",
              "- 出典の形式が正しくても、検索で取得していないページを書く場合があります。新しいルールは、この不整合をLLMによる採点を追加せずに検出します。",
              "- 取得ページとの一致は、ページ本文が回答を意味的に裏付けていることまでは保証しません。意味的な正しさは、人の確認や別の評価で補います。",
              "- 演習のSTEP 1〜3と実装後の反復測定は、同じ5ルールで測定する構成です。講師の4ルールによるベースラインとの合格率を同一条件として扱いません。失敗を通す目的で閾値・退行ケース・判定ルールを緩めないことが重要だと考えます。",
              "", "### 発展用の準備状況", ""]
    if ci_complete(ci):
        lines += ["発展の実行記録もあります。出典指示の削除時に段階0が通り段階1が失敗し、復旧後に段階1が成功したことを記録しました。確認用PRはマージせずに閉じました。", "",
                  f"- 失敗時のActions：{cell(ci['failed_run_url'])}", f"- 復旧後のActions：{cell(ci['passed_run_url'])}",
                  f"- 確認用PR：{cell(ci['test_pr_url'])}"]
    elif ci:
        lines += ["CIの記録はありますが、失敗・復旧成功・確認用PRをマージせず閉じたことの証拠がそろっていないため、発展の実施完了とは記載しません。"]
    elif (project_root / ".github/workflows/gate.yml").exists():
        lines += ["ワークフローは設定済みです。PRによる失敗と復旧成功は未確認のため、発展の実行完了とは記載していません。ActionsのAPIキー未設定で段階1が省略された緑表示は、実APIゲート成功とは区別します。"]
    else:
        lines += ["PRによるActionsの実行は未確認です。今回は実装課題の結果を提出対象とします。"]
    lines += ["", "### 証拠ファイル", "",
              "この文書は保存された実行結果から生成しています。`step1.json`、`step2.json`、`step3.json`、`implementation.json`、`tests.json` が根拠です。存在しない記録は未確認と表示しています。教材に載っている数値・run IDを自分の実測値として転記していません。", ""]
    return "\n".join(lines), bool(complete)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("lectures/08/answer.md"))
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--require-complete", action="store_true",
                        help="Write the honest report, but exit 2 if recorded exercises remain incomplete.")
    args = parser.parse_args(argv)
    report, complete = render(args.evidence_dir, args.project_root)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(report, encoding="utf-8")
    print(f"解答を生成しました: {args.output}")
    print("演習・実装の実行記録を確認しました。" if complete else "未完了・未確認の項目があります。内容を確認してください。")
    return 2 if args.require_complete and not complete else 0


if __name__ == "__main__":
    raise SystemExit(main())
