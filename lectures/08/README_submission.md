# 第8回：実装・発展を提出する手順

対象：`Toshi20241/lecture-ai-engineering-2026`

## 最初に行うこと

`lec08_prepare.py` をダウンロードし、ご自身のCodespacesのファイル一覧へドラッグしてアップロードします。ターミナルを開き、リポジトリ直下で次を1回実行します。

```bash
python3 lec08_prepare.py --run
```

第8回の公式開始コミットから `lec08` ブランチを作り、ページ照合の実装、23件の追加テスト、Actions設定、実行記録用スクリプトを配置します。既に `lec08` があれば、そのブランチの内容と差分が合うことを確認します。前の回で編集中のファイルがある場合は、既存の変更を保持するため別の作業フォルダを作る場合があります。最後に表示された「作業場所」で以後の操作を行ってください。

続いて単体テスト、STEP 1（変更前）、STEP 2（出典指示を削除）、STEP 3（指示を復旧）、実装後の3回測定を実行します。通常は数分かかります。STEP 2では課題指定の出典指示1行だけを一時的に削除し、実行終了・エラー・Ctrl+Cの場合も元の内容へ戻します。API制限等で止まった場合も、測定結果を成功に置き換えません。

`GEMINI_API_KEY` がない場合は実API検証を行わず、未実行と記録します。第1回で使用したCodespaces secretが、このリポジトリでも使用できる設定か確認し、必要ならCodespacesを再起動してください。

## 作成される提出内容

| ファイル | 内容 |
|---|---|
| `app/gate.py` | 全引用の `(回, ページ)` を検索結果と照合。既存4判定を維持し、5つ目の判定を追加 |
| `tests/test_gate_citation_pages.py` | 正常・未取得・複数引用・回違い・空引用・範囲指定等の23テスト |
| `.github/workflows/gate.yml` | 配布のActions設定と同一のワークフロー |
| `lectures/08/answer.md` | 実行結果に基づいて生成する演習・宿題の回答 |
| `lectures/08/evidence/` | 実際の各run ID、指示・判定ルールのハッシュ、結果、検索取得ページの記録 |
| `scripts/lec08_*.py` | 実行、記録の取得、解答生成、発展の操作・証拠確認 |

新しい `citation_pages` ルールは、`第2回・PDF p.51, p.52` の両方を調べます。1ページでも未取得なら不合格です。ページ番号が同じでも講義回が異なれば一致としません。ページ範囲は中間ページも必要です。出典なしの回答が空集合の判定で通ることも防ぎます。

全ての演習runを同じ追加済み5ルールで比較します。配布ベースラインは4ルールなので、合格率の単純比較を避け、共通指標を区別します。判定ルール自体の版・ハッシュと、回答単位のページ照合合格率もMLflowへ残します。取得ページの一致が、回答内容の意味的な正しさまで保証するとは記載しません。

## 実行後に確認するところ

`lectures/08/answer.md` を開き、STEP 1が合格、STEP 2が段階1の品質判定で不合格、STEP 3が合格、実装後3回が合格となっているか確認します。実測が異なる場合はその結果がそのまま書かれます。APIエラーや実行省略は合格扱いになりません。

MLflowも開いて `search_materials` の出力と回答を見比べてください。スクリプトが保存した取得ページの記録と、本人が画面で確認したことは区別して記述しています。

```bash
uv run --with mlflow==3.18.0 mlflow server --backend-store-uri sqlite:///.cache/mlflow/mlflow.db --port 5000
```

表示されたポート5000をブラウザーで開き、`lec08-gate` のrunを選びます。終わったらこのターミナルでCtrl+Cを押します。

実装後の測定だけ再実行する場合：

```bash
uv run --with mlflow==3.18.0 python -m scripts.lec08_run --only implementation
```

過去の測定と解答は `.cache/mlflow/lec08-history/` に残ります。合格するまでの失敗を消して成功だけ測ったことにはしないでください。プロセスを強制終了して出典指示の一時変更が残った場合は、次で復旧できます。

```bash
python -m scripts.lec08_run --restore-agent
```

## 発展：Actionsで失敗と復旧成功を確かめる

### 1．lec08を保存してpushする

実行後の内容を読み、次を実行します。必要なファイルだけを追加します。

```bash
git add app/gate.py tests/test_gate_citation_pages.py .github/workflows/gate.yml scripts/lec08_*.py lectures/08/answer.md lectures/08/evidence lectures/08/README_submission.md lectures/08/pr_body.md
git commit -m "第8回 引用ページ検証と実行記録を追加"
git push -u origin lec08
```

### 2．Actions用のAPIキーを登録する

リポジトリの **Settings → Secrets and variables → Actions** で `GEMINI_API_KEY` を登録します。Codespaces secretとは別です。既に登録していれば追加作業は不要です。

`gh` を使えるCodespacesなら、既存の環境変数からキーを画面へ表示せず登録できます。

```bash
python -c 'import os, subprocess; subprocess.run(["gh", "secret", "set", "GEMINI_API_KEY", "--repo", "Toshi20241/lecture-ai-engineering-2026"], input=os.environ["GEMINI_API_KEY"], text=True, check=True)'
```

forkのActions画面で実行が無効になっている旨の表示があれば有効化します。配布ワークフローはキー未登録でも段階0だけで緑になり得るため、段階1が実行されたことを確認します。

### 3．故意の退行PRを作る

```bash
python -m scripts.lec08_ci_demo prepare
git push -u origin lec08-gate-test
gh pr create --repo Toshi20241/lecture-ai-engineering-2026 --base lec08 --head lec08-gate-test --title "第8回 品質ゲートの退行確認" --body "出典指示の削除による段階1の失敗と、復旧後の成功を確認します。確認後はマージせず閉じます。"
gh pr checks lec08-gate-test --repo Toshi20241/lecture-ai-engineering-2026 --watch
```

`prepare` は、課題指定の出典指示1行のみを削除して、そのファイルのみをコミットします。`gh` が未認証なら、GitHub画面から同じ向きのPRを作成して構いません。

ここでは **段階0成功・段階1失敗** が狙いです。失敗したActionsのURLを控えます。API障害・キー未設定・依存関係エラーは、品質退行を確認したことにはなりません。

### 4．指示を復旧し、確認PRを閉じる

```bash
python -m scripts.lec08_ci_demo restore
git push
gh pr checks lec08-gate-test --repo Toshi20241/lecture-ai-engineering-2026 --watch
```

段階1も成功したActionsのURLを控えます。確認用PRのURLも控え、**マージせずに閉じます**。

```bash
gh pr close lec08-gate-test --repo Toshi20241/lecture-ai-engineering-2026
git switch lec08
```

### 5．実在するCI記録から回答へ反映する

次の3つのURLを実際のURLに置き換えます。

```bash
python -m scripts.lec08_ci_collect --failed-run 失敗時ActionsのURL --passed-run 復旧後ActionsのURL --pr 確認用PRのURL --output lectures/08/evidence/ci_evidence.json
python -m scripts.lec08_report --evidence-dir lectures/08/evidence --output lectures/08/answer.md --require-complete
git add lectures/08/answer.md lectures/08/evidence/ci_evidence.json
git commit -m "第8回 Actionsの失敗と復旧成功を記録"
git push
```

収集スクリプトはGitHubからrun・各ステップ・ログ・PR状態を読み、失敗→復旧成功と未マージ終了を確認します。`stage1 skipped` を成功として登録しません。確認できなければ停止します。

## 最終提出PR

提出先は **自分のforkのmain** です。確認用の `lec08-gate-test → lec08` PRとは別です。

```bash
gh pr create --repo Toshi20241/lecture-ai-engineering-2026 --base main --head lec08 --title "第8回 変更を記録し品質ゲートで止める" --body-file lectures/08/pr_body.md
```

既に提出PRがある場合は、新規PRを作らず同じ `lec08` へpushすれば更新されます。講座の提出フォームでPRのURLを求められる場合は、そのURLを登録します。今回の資料ではフォームのURLは確認できません。

Actionsが赤くなることと、マージを実際に禁止することは別です。運用では必須ステータスチェックを設定し、ゲート・評価セット・閾値・ワークフロー等をCODEOWNERSと必要なレビュー設定で保護します。ここではこれらの管理設定を実施済みとは記載していません。

## 提供時点での確認範囲

公式の `lec08-start` を使ったAI準備環境で、既存28件＋追加23件＝**51件のテストが成功**しました。実際のGemini API評価、ユーザーのActions、push、提出PRの作成はまだ実行していません。初期の解答ファイルは、この区別が分かるように未実行の欄を残しています。`--run` が実測を取得すると、その結果で更新されます。

宿題資料は「基礎・実装・発展のどれか1つで完了」としており、点数配分は示されていません。この一式は実装と発展の要件、および実行証拠と考察の充実を目指して作成しています。

## 参照

- ご提供の「第8回 宿題」PDF p.2、4〜7
- ご提供の「第8回_演習資料」PDF p.7〜16、20〜23
- ご提供の「第8回_講義資料」PDF p.26、37、40〜41
- 公式教材：<https://github.com/matsuolab/lecture-ai-engineering-2026/tree/lec08-start/lectures/08>
- GitHub公式・ブランチ保護：<https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches>
- GitHub公式・CODEOWNERS：<https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners>
