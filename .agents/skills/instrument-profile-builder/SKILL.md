---
name: instrument-profile-builder
description: >
  Create structured, token-efficient instrument profile YAML files from manufacturer
  user manuals, programming guides, or SCPI command lists for PyVISA automation.
  Supports DC power supplies, electronic loads, digital multimeters (DMM), and
  oscilloscopes (ASCII scalar measurements only; no binary waveform transfer).
---

# Instrument Profile Builder Skill

このSkillは、メーカーの取扱説明書（PDF・テキスト・Markdown）やSCPIコマンドリストから、
制御コード生成Skill（`pyvisa-fleet-coder`）が参照する**機器プロファイルYAML**を作成します。

## 対象カテゴリとテンプレート

作業開始時に必ず対象機器のカテゴリを特定し、対応するテンプレートを読み込んでベースにすること。

| カテゴリ | `instrument.category` | テンプレートファイル |
|---|---|---|
| DC電源 | `dc_power_supply` | `templates/dc_power_supply.yaml` |
| 電子負荷 | `electronic_load` | `templates/electronic_load.yaml` |
| DMM | `dmm` | `templates/dmm.yaml` |
| オシロスコープ | `oscilloscope` | `templates/oscilloscope.yaml` |

## 作成ワークフロー

1. **テンプレート読み込み**: 対象カテゴリのテンプレートをそのまま骨格としてコピーする。
2. **機器メタデータ記入 (`instrument`)**:
   - `id`: `<manufacturer>_<model>` を小文字スネークケースで統一（例: `kikusui_pmx18_5a`）。
   - `idn_expected_regex`: 取説の `*IDN?` 応答例から、機種を確実に識別できる正規表現を書く（例: `^KIKUSUI,PMX18-5A,`）。シリアル番号やファームウェア版数は前方一致またはワイルドカードで許容する。
   - `comm_defaults`: 取説記載の終端文字（`\n`, `\r\n` 等）と標準タイムアウトを記載する。
3. **安全停止仕様の記入 (`safety`)**:
   - `shutdown_priority`: 終了・異常時に停止させる優先順（小さい値から先に実行）。
     - 目安: 電子負荷 `10` → DC電源 `20` → DMM `80` → オシロスコープ `90`
   - `safe_state_commands`: 出力OFFや入力OFFなど、異常時に必ず送るべきSCPIコマンド配列を記入する。
   - `error_query`: エラーキュー確認コマンド（通常 `SYST:ERR?`）。非対応なら `null`。
4. **標準コマンド枠の記入 (`commands`)**:
   - テンプレートにある標準キー名を**変更しない**こと。
   - コマンドはプレースホルダ形式（例: `VOLT {value:.4f}`, `CHAN{ch}:SCAL {volts_per_div:.6g}`）で記述する。
   - 数値パラメータに機器仕様上の範囲がある場合は `min` / `max` を必ず記入する（実機保護のバリデーションに使われる）。
   - 完了待ちが必要なコマンドには `needs_opc: true`、応答に時間がかかるコマンドには `timeout_override_ms` を設定する。
   - **設定後リードバック検証 (`verify`)**: 電源の電圧・電流制限・OVP/OCP・出力ON/OFF、電子負荷のモード・電流値・入力ON/OFF、オシロのレンジ・表示切替など、設定反映の確認が重要なコマンドには `verify` ブロック（`scpi`、`param`、必要に応じ `rel_tol` / `abs_tol` / `map` / `delay_ms`）を必ず記入する。リードバッククエリが取説で確認できない場合は推測せず `verify: { scpi: null }` とし `# TODO: 取説で未確認` を残す。
5. **固有コマンドの追加 (`extra_commands`)**:
   - テンプレートに枠がない機種固有コマンド（例: トラッキング設定、ダイナミック負荷、リモートセンス、オシロの計測スロット設定等）は `extra_commands` に追加する。
   - **バイナリ波形転送関連コマンド（`CURV?`, `WAV:DATA?` 等）は収録しない。**
6. **注意点・罠の抽出 (`quirks`)**:
   - 取説の本文や注記に書かれている運用上の制約を箇条書きで残す。
   - 例: 「出力ON後の安定待ち時間」「コマンド実行順序の制約」「リモート状態からローカルに戻すコマンド」「`*OPC?` ではなく `query_acq_state` ポーリングが必要な操作」「計測不可時の異常値（`9.9E37` 等）」など。
7. **出力と検証**:
   - 出力先: ユーザー指定がなければ `instruments/<instrument.id>.yaml`。
   - YAML構文エラーがないことを確認する。

## 厳守ルール（ハルシネーション防止）

- **推測でSCPIコマンドを書かないこと。** 取説・コマンドリストに記載が確認できない項目は、テンプレートのキーを残したまま `scpi: null` とし、コメントに `# TODO: 取説で未確認` と明記する。
- 取説に複数モデル（シリーズ共通マニュアル）が載っている場合は、ユーザー指定モデルの定格（最大電圧・電流・チャンネル数）のみを抽出する。
- 作業完了時、**「未確認で `null` にした項目」「確認すべき定格・仕様の前提」**を簡潔な箇条書きでユーザーに報告すること。
