# PyVISA Multi-Instrument Control & Agent Skills

複数台の計測器（オシロスコープ・DMM・DC電源・電子負荷）を PyVISA で安全に制御するためのプロジェクトおよび Agent Skills パッケージです。

2つのワークスペーススキル（`/instrument-profile-builder` と `/pyvisa-coder`）を組み合わせることで、取扱説明書から抽出した機器仕様 YAML に基づく安全な測定コードを生成・実行できます。

![PyVISA Agent Skills Overview](docs/images/overview.png)

## 環境・セットアップ

- **Python**: 3.13 以上
- **依存パッケージ**: `pyvisa`, `pyvisa-py`, `pyyaml`

`uv` を使う場合:

```bash
uv sync
```

`pip` を使う場合:

```bash
pip install pyvisa pyvisa-py pyyaml
```

> **VISA バックエンドについて**: `pyvisa-py` を使う場合は `instruments/bench.yaml` の `visa_backend` に `"@py"` を指定します。NI-VISA 等を使う場合は `""` を指定してください。

## ディレクトリ構成

```text
.
├── .agents/skills/
│   ├── instrument-profile-builder/      # Skill A: 取説・コマンドリスト -> 機器YAML生成
│   │   ├── SKILL.md
│   │   └── templates/
│   │       ├── dc_power_supply.yaml
│   │       ├── electronic_load.yaml
│   │       ├── dmm.yaml
│   │       └── oscilloscope.yaml
│   └── pyvisa-coder/                    # Skill B: 機器YAML -> 複数台制御コード生成
│       ├── SKILL.md
│       ├── templates/
│       │   ├── bench_config.yaml        # instruments/bench.yaml の雛形
│       │   ├── instruments-template.py  # device/base.py の雛形
│       │   └── example.py               # main.py の雛形
│       └── references/
│           └── coding_guidelines.md
├── instruments/                         # ベンチ構成 & 機器プロファイルYAML
│   ├── bench.yaml                       # 論理名 <-> VISAアドレス <-> 機器YAMLの紐付け
│   ├── rigol_mso5074.yaml               # 例: RIGOL MSO5074
│   └── siglent_spd4323x.yaml            # 例: Siglent SPD4323X
├── device/                              # 生成された機器ラッパークラス群
│   ├── __init__.py
│   ├── base.py                          # BaseInstrument / InstrumentBench
│   └── <instrument_id>.py               # 例: rigol_mso5074.py
├── src/pyvisa_instrument_control/
│   └── main.py                          # 生成されたメイン測定スクリプト
└── pyproject.toml
```

## 使い方

### Step 1: 機器プロファイル YAML を用意する（`/instrument-profile-builder`）

1. チャットで `/instrument-profile-builder` を呼び出し、メーカー取扱説明書（PDF・テキスト・Markdown）や SCPI コマンドリストと対象型番を渡します。
2. `instruments/<manufacturer>_<model>.yaml`（例: `instruments/rigol_mso5074.yaml`）が生成されます。
   - すでに `instruments/` 配下に目的の機器 YAML が用意されている場合、この手順は省略できます。

### Step 2: 制御コードを生成する（`/pyvisa-coder`）

1. チャットで `/pyvisa-coder` を呼び出します。
2. 対話で以下を伝えます:
   - 使用する計測器（機種・論理名）、VISA アドレス、バックエンド（`"@py"` / `""`）
   - 実施したい測定・設定手順と出力形式（コンソール・CSV・PNG 保存など）
3. スキルが以下を自動実行します:
   - `instruments/` 内に必要な機器 YAML が揃っているか確認（不足時は中断して通知）
   - `instruments/bench.yaml` の生成・確認
   - `device/base.py` と各機器クラス `device/<instrument_id>.py` の生成
   - プロジェクト構成に応じたメインスクリプト（`src/<package>/main.py` またはルート直下 `main.py`）の生成

> **SCPI コマンドが不足している場合**: 要件に必要なコマンドが機器 YAML に未定義、または `scpi: null` の場合、`/pyvisa-coder` は推測でコードを書かずに停止し、取説をもとに機器 YAML を更新するよう案内します。

### Step 3: 実機でスクリプトを実行する

`pyproject.toml` のエントリポイント経由で実行します:

```bash
uv run pyvisa-instrument-control
```

引数オプション（例: 保存先パス指定 `--output`）がある場合は以下のように指定します:

```bash
uv run pyvisa-instrument-control --output output/capture.png
```

## `instruments/bench.yaml` の書式例

`address` には PyVISA に直接渡せる VISA リソース文字列を指定します。

```yaml
visa_backend: "@py"

instruments:
  scope1:
    address: "TCPIP0::192.168.0.13::INSTR"
    profile: "rigol_mso5074.yaml"

  power_supply1:
    address: "TCPIP0::192.168.0.14::5025::SOCKET"
    profile: "siglent_spd4323x.yaml"
```

## 収録サンプルコードについて

本リポジトリには、`/pyvisa-coder` で生成した **RIGOL MSO5074 オシロスコープ** 向けの動作サンプルコード一式が収録されています。

### サンプルの動作内容（`src/pyvisa_instrument_control/main.py`）

1. `instruments/bench.yaml` の論理名 `scope1` 経由で MSO5074 に接続し、`*IDN?` で機種一致を検証します。
2. 各チャンネルを設定し、設定ごとに `verify` リードバック照合を行います:
   - **CH1**: 表示 `ON`、垂直オフセット `-40 mV`（`-0.04 V`）
   - **CH2**: 表示 `ON`、垂直オフセット `0 mV`（`0.0 V`）
   - **CH3 / CH4**: 表示 `OFF`
3. `:STOP` で波形取り込みを停止し、`:TRIG:STAT?` ポーリング（`wait_stopped`）で `STOP` 状態を確認します。
4. `:DISP:DATA?`（VXI-11 EOI 終端向けの `expect_termination: false` 指定）で画面の BMP バイナリを取得し、Python 標準ライブラリ（`struct` + `zlib`）のみで PNG に変換して `output/scope1_ch1_ch2_stop.png`（`--output` で変更可）へ保存します。
5. `:SYST:ERR?` で機器エラーキューを確認し、終了時（例外・`Ctrl+C` 時も含む）は `with` ブロックの `__exit__` により `:SYST:LOCK OFF` とクローズを自動実行します。

### サンプルファイル一覧

| ファイル | 役割 |
|---|---|
| `instruments/bench.yaml` | 論理名 `scope1` と VISA アドレス・プロファイル YAML の紐付け |
| `instruments/rigol_mso5074.yaml` | RIGOL MSO5074 の SCPI・定格・`verify`・`safety`・`quirks` 定義 |
| `instruments/siglent_spd4323x.yaml` | Siglent SPD4323X DC 電源のプロファイル定義（追加ベンチ構成例） |
| `device/base.py` | 共通基底クラス `BaseInstrument` とベンチ管理クラス `InstrumentBench` |
| `device/rigol_mso5074.py` | `BaseInstrument` 継承の MSO5074 ラッパー（`wait_stopped`・BMP→PNG 変換など `quirks` 対応済み） |
| `src/pyvisa_instrument_control/main.py` | 上記シナリオを実行するエントリポイント（`uv run pyvisa-instrument-control`） |

> 自分の環境でサンプルを実行する場合は、`instruments/bench.yaml` の `address` を実機の VISA アドレスに書き換えてから `uv run pyvisa-instrument-control`（出力先変更時は `--output output/capture.png`）を実行してください。

## 組み込まれている安全設計（必須アーキテクチャ規約）

`/pyvisa-coder` が生成するコードは、以下の 7 つの規約を構造的に強制します。

1. **開始前の全台 `*IDN?` 検証**: 測定開始前に全機器へ `*IDN?` を送信し、`idn_expected_regex` との一致を確認。1台でも応答なし・不一致があれば即座にクローズして中断します。
2. **VISA アドレスのハードコード禁止**: Python コード内には `TCPIP0::...` 等を書かず、必ず `instruments/bench.yaml` の論理名経由で取得します。
3. **パラメータ制約チェック**: 機器 YAML の型・`min`・`max`・`enum`（およびチャンネル／プローブ倍率別の制約）を送信前に検証します。
4. **未定義・`null` コマンドの憶測禁止**: 未定義または `scpi: null` のコマンドは `CommandNotSupportedError` で拒否し、推測送信を防ぎます。
5. **`shutdown_priority` 順の安全停止**: `with InstrumentBench(...)` の `__exit__` により、正常終了・例外発生・`Ctrl+C`（`KeyboardInterrupt`）のいずれでも `shutdown_priority` の昇順（例: 電子負荷 `10` → DC電源 `20` → DMM `80` → オシロ `90`）で安全停止コマンドを実行します。
6. **`quirks` のコード＆コメント反映**: 安定待ち `time.sleep(...)`、操作順序、`:TRIG:STAT?` ポーリング、異常センチネル値（`9.9E37` 等）対策などをコードとコメントの両方に反映します。
7. **設定後リードバック検証とエラー確認**: `verify` 定義があるコマンドは送信後に自動で読み戻し照合を行い、`safety.error_query` 対応機種では機器エラーキューも確認します。
