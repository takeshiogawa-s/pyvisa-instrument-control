# PyVISA Multi-Instrument Agent Skills

複数台の計測器（オシロスコープ・DMM・DC電源・電子負荷）を PyVISA で安全に制御するための Agent Skills パッケージです。

## ディレクトリ構成

```text
.agents/skills/
├── instrument-profile-builder/          # Skill A: 取説・コマンドリスト -> 機器YAML生成
│   ├── SKILL.md
│   └── templates/
│       ├── dc_power_supply.yaml
│       ├── electronic_load.yaml
│       ├── dmm.yaml
│       └── oscilloscope.yaml
└── pyvisa-coder/                          # Skill B: 機器YAML -> 複数台制御コード生成
    ├── SKILL.md
    ├── templates/
    │   ├── instruments-template.py      # 複数台管理・一括 *IDN? 検証・優先順安全停止
    │   ├── bench_config.yaml            # ベンチ接続設定の雛形
    │   └── example.py                   # main.py の雛形
    └── references/
        └── coding_guidelines.md
```

## 前提パッケージ

```bash
pip install pyvisa pyvisa-py pyyaml
```

## 基本的な使い方

1. `.agents/skills/` をプロジェクトルートに配置します。
2. **Skill A (`instrument-profile-builder`)** にメーカー取扱説明書やコマンドリストを渡し、機器ごとのプロファイル YAML を `instruments/<メーカー>_<型番>.yaml` として作成します。
3. `instruments/bench.yaml` を作成し、論理名・VISAアドレス・機器プロファイルYAMLを紐付けます（`templates/bench_config.yaml` を参照）。
4. **Skill B (`pyvisa-coder`)** に `instruments/bench.yaml` と測定要件を伝え、機器ごとのラッパークラス（`device/<instrument_id>.py`）とエントリポイント／スクリプトを生成します（`src/<package>/` 構成では `src/<package>/main.py`、フラット構成ではルート直下に配置）。
   - 生成コードは最初に全機器へ `*IDN?` を送信し、全台の応答と機種一致を確認してから測定処理に進みます。
   - 正常終了・例外発生・`Ctrl+C` のいずれでも `shutdown_priority` 順に安全停止コマンドを実行してクローズします。
