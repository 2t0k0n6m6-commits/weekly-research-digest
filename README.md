# weekly-research-digest

3つの研究論文リポジトリ（`daily-ai-papers` / `weekly-xafs-research`（週次・日曜朝更新） / `daily-inorganic-chem-papers`）の直近7日分レポートを横断集計し、**今週の必読 TOP 5** および **XAFS × 無機化学/触媒 × AI/ML の交差点（クロスオーバー）論文**、注目キーワード・手法トレンドを自動生成する週次ダイジェストリポジトリです。

- 定期実行: 毎週日曜 21:00 JST（`reports/YYYY-Www.md` & `reports/latest.md` 蓄積＋Artifact保存）
- Python 3.12 標準ライブラリのみ
- **Privateリポジトリ参照について**: `weekly-xafs-research`（週次・日曜朝更新） / `daily-inorganic-chem-papers` が Private の場合、GitHub Actions から自動読み込みするにはリポジトリの Secrets に `CROSS_REPO_TOKEN`（対象リポジトリの Contents: Read-only 権限を持つ Fine-grained PAT）を登録してください。ローカル環境や Antigravity スキルからは `--local-root` 経由で直接3リポジトリを横断集計できます。
