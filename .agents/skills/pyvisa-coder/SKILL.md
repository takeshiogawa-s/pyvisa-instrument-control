---
name: pyvisa-coder
description: >-
  Generate safe, multi-instrument PyVISA Python control code from instrument profile
  YAML files in instruments/ and bench configuration in instruments/bench.yaml.
  Use when the user asks to write PyVISA measurement scripts, device wrapper classes,
  or multi-instrument bench automation.
---

# PyVISA Coder Skill

このSkillは、`instrument-profile-builder` スキル等で作成された `instruments/` 配下の機器プロファイルYAMLと `instruments/bench.yaml` を参照し、複数台の計測器を安全に制御する Python コードを生成します。

> **重要**: 機器プロファイルYAMLの新規作成自体は本スキルの責務外です（`instrument-profile-builder` スキルを使用します）。

## テンプレートとリファレンス

| 種別 | パス | 用途 |
|---|---|---|
| ベンチ設定テンプレート | [templates/bench_config.yaml](./templates/bench_config.yaml) | `instruments/bench.yaml` の生成雛形 |
| 機器基底テンプレート | [templates/instruments-template.py](./templates/instruments-template.py) | `device/base.py`（`BaseInstrument` / `InstrumentBench`） |
| メインスクリプト雛形 | [templates/example.py](./templates/example.py) | `main.py` のテンプレート |
| コーディング指針 | [references/coding_guidelines.md](./references/coding_guidelines.md) | `quirks` 反映・`verify`・エラー処理の実装ガイド |

---

## 作業ワークフロー

1. **使用機器と測定要件のヒアリング**
   - ユーザーから、使用する計測器（機種・論理名）、VISAアドレス（例: `TCPIP0::192.168.0.13::INSTR`, `TCPIP0::192.168.0.14::5025::SOCKET`, `USB0::...::INSTR`）、使用バックエンド（`"@py"` または `""`）、実施したい測定手順を確認する。

2. **機器プロファイルYAMLの存在確認**
   - `instruments/` フォルダ内に、使用するすべての計測器の仕様YAMLが存在するか確認する。
   - **1機種でもYAMLが存在しない場合は、コード生成を進めずに不足している機器YAMLがない旨をユーザーへ必ず伝える**（必要に応じて `instrument-profile-builder` スキルでの作成を提案する）。

3. **`instruments/bench.yaml` の生成／確認**
   - [templates/bench_config.yaml](./templates/bench_config.yaml) を参考に、`instruments/bench.yaml` を作成または確認する。
   - 接続先は `address` に VISA リソース文字列を直接指定する方式を用いる（既存の `instruments/bench.yaml` がある場合はユーザー指定の機器構成と整合しているか確認する）。

4. **機器YAMLの仕様把握**
   - `instruments/bench.yaml` に記載された全機器のプロファイルYAMLを読み込み、`instrument` / `safety` / `commands` / `extra_commands` / `quirks` を完全に把握する。
   - 今回の測定要件で必要なコマンドが `scpi: null` または未定義である場合は、この時点でユーザーに機器プロファイルYAMLの更新を促す。

5. **機器クラスの生成（必ず `device/` 配下に配置）**
   - プロジェクトルート直下の `device/` フォルダに生成する（`device/__init__.py` を用意する）。
   - `device/base.py` が存在しない場合は [templates/instruments-template.py](./templates/instruments-template.py) をベースに配置する（既存の `device/base.py` にプロジェクト固有の修正がある場合は破壊せず尊重する）。
   - 各計測器について、`BaseInstrument` を継承したクラスを `device/<instrument_id>.py` として生成する。
   - YAML の `commands` / `extra_commands` に対応する型ヒント付きメソッドを用意し、`quirks` に記載された注意事項を**コードとコメントの両方**に必ず反映する（実装パターンは [references/coding_guidelines.md](./references/coding_guidelines.md) を参照）。

6. **メインスクリプトの生成（プロジェクト構成に応じて自動配置）**
   - [templates/example.py](./templates/example.py) を参考に、測定ロジックを実装する。
   - 出力先は対象プロジェクトのディレクトリ構成から自動判定する（特定のパッケージ名をハードコードしない）:
     - `src/<package>/` 構成が存在する場合: `src/<package>/main.py`（またはユーザー指定ファイル）
     - フラット構成の場合: プロジェクトルート直下の `main.py`（またはユーザー指定ファイル）
   - `src/<package>/main.py` からルート直下の `device/` を確実に `import` できるよう、`pyproject.toml` のパッケージ探索設定またはプロジェクトルートへの `sys.path` 解決を適切に組み込む。

7. **検証と完了報告**
   - 生成した Python ファイルすべてに対して構文チェック（`python -m py_compile` 等）を実行し、エラーがないことを確認する。
   - 下記の「必須アーキテクチャ規約」7項目をすべて満たしているか確認する。
   - 実装したクラス・ファイル一覧、コードへ反映した `quirks` 対策、未対応（`scpi: null`）だった機能があればその旨をユーザーへ簡潔に報告する。

---

## 必須アーキテクチャ規約（厳守）

1. **開始前の全台 `*IDN?` 通信・機種検証**
   - 測定開始前に、対象ベンチの全機器へ `*IDN?` を送信し、応答があることと `idn_expected_regex` に一致することを検証する。
   - **1台でも応答がない、または機種が一致しない場合は、接続済み機器をクローズして中断し、測定処理を絶対に前へ進めない。**

2. **VISAアドレスのハードコード禁止**
   - Pythonコード内に `TCPIP0::...` や `USB0::...` 等の VISA アドレスを直接書かない。
   - 必ず `instruments/bench.yaml` の論理名（例: `"power_supply1"`, `"scope1"`）経由で機器インスタンスを取得する。

3. **パラメータ制約（`min` / `max` / `enum`）の厳格チェック**
   - 機器YAMLの `params` に定義された `min` / `max` / `enum` および型制約を送信前に必ず検証する。
   - さらに、モードやチャンネルごとに上限が変わる制約が `quirks` にある場合（例: 多ch電源の独立/直列/並列上限、オシロのTimebaseモード別範囲）は、ラッパークラス側でも追加チェックを行う。

4. **未定義・`null` SCPIコマンドの憶測禁止**
   - プロファイルYAMLに定義されていない、または `scpi: null` のコマンドを推測で書かない。
   - 必要なSCPIコマンドが不足している場合は `CommandNotSupportedError` 相当で停止させ、ユーザーに機器プロファイルYAMLの更新を促す。

5. **`shutdown_priority` 準拠の安全終了と `with` 構造の維持**
   - 終了・異常時は `safety.shutdown_priority` の昇順（小さい値から先、例: 電子負荷 `10` → DC電源 `20` → DMM `80` → オシロ `90`）で `safe_state_commands` を実行し、確実にクローズする。
   - 測定ループ内で `KeyboardInterrupt`（`Ctrl+C`）や通信例外が起きても、`with` ブロックの `__exit__` により必ず安全停止が走る構造を維持する。

6. **`quirks` のコード＆コメント反映**
   - 読み込んだ各機器YAMLの `quirks` セクションに記載された注意事項（安定待ち `time.sleep(...)`、コマンド順序、モード切替前の入力OFF要件、オシロの Single 完了待ち方式 `query_acq_state` ポーリング、計測不可時のセンチネル値 `9.9E37` / `abs(val) > 1e30` 判定等）を、生成する**コードとコメントの両方に必ず反映**する。

7. **設定後リードバック検証（`verify`）とエラーキュー確認（`error_query`）**
   - コマンド定義に `verify` ブロック（`verify.scpi` が非 `null`）がある設定コマンドは、設定後にリードバック照合を実行して設定反映を保証する。
   - `safety.error_query` が `null` でない機器については、適切なタイミングでエラーキューを照会し、機器側エラーを見逃さない。
