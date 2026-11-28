# PyVISA Coder 実装ガイドライン

`device/<instrument_id>.py` および `main.py` を生成する際の標準パターンと安全規約の詳細です。

---

## 1. 機器クラスの実装パターン (`device/<instrument_id>.py`)

各機器クラスはルート直下の `device/base.py`（`templates/instruments-template.py`）の `BaseInstrument` を継承します。

```python
from __future__ import annotations

import math
import time

from device.base import BaseInstrument, InstrumentError, ParameterValidationError


class ExampleScope(BaseInstrument):
    """例: オシロスコープ用ラッパークラス。"""

    EXPECTED_PROFILE_ID = "vendor_scope_model"

    def wait_single_complete(self, timeout_s: float = 10.0, poll_interval_s: float = 0.05) -> None:
        """[quirks対応] *OPC? が使えない機種では query_acq_state のポーリングで完了待ちする。"""
        deadline = time.monotonic() + timeout_s
        self.send_command("single_acquire")
        while time.monotonic() < deadline:
            state = str(self.query_command("query_acq_state")).strip().upper()
            if state == "STOP":
                return
            time.sleep(poll_interval_s)
        raise InstrumentError(f"[{self.logical_name}] Single取り込みがタイムアウトしました。")
```

### 実装時の必須ポイント
- `EXPECTED_PROFILE_ID` に機器YAMLの `instrument.id` を設定し、取り違えを防ぐ。
- SCPI文字列をメソッド内に直接ハードコードせず、必ず `self.send_command(...)` / `self.query_command(...)` 経由でYAML定義コマンドを呼び出す。
- プロファイルYAMLで `scpi: null` になっている操作をラップする必要がある場合は、勝手にSCPIを書かず、`self.send_command("<cmd_name>")` によって `CommandNotSupportedError` が送出される構造にするか、ユーザーにYAML更新を依頼する。

---

## 2. カテゴリ別 `quirks` 反映パターン（コード＋コメント両方）

読み込んだ機器YAMLの `quirks` に該当項目がある場合、**該当処理のコードとコメントの両方**に必ず反映します。

### A. DC電源 (`dc_power_supply`)
- **出力ON後の安定待ち**: `set_output(..., state="ON")` 後に `time.sleep(...)` を入れ、負荷容量に応じた安定待ちをコメント付きで明記する。
- **チャンネル別・直並列モード別定格上限**: YAMLの `min`/`max` が全モードを包含している場合（例: CH1とCH2で上限が異なる、直列/並列切替で上限が変わる等）、ラッパーメソッド側で追加の `ParameterValidationError` チェックを行う。
- **保護機能（OCP/OVP）の有効化順序**: 値設定とは別に有効化コマンド（例: `set_ocp_state`）が必要な場合は、セットアップ手順に組み込みコメントで理由を説明する。

### B. 電子負荷 (`electronic_load`)
- **モード・レンジ切替前の入力OFF**: `quirks` に「入力OFF時のみ切替可」とある場合、切替メソッド内で入力状態の確認または事前 `set_input(state="OFF")` を行い、コメントに根拠を書く。
- **電流変更後の安定待ち**: ステップ測定時の `time.sleep(...)` を確保する。

### C. DMM (`dmm`)
- **`MEAS:*?` による設定リセット回避**: NPLCや固定レンジを維持する測定では `quick_meas_*` ではなく `configure_*` + `read_value` を用いる。
- **高NPLC時のタイムアウト**: `timeout_override_ms` を尊重し、必要ならNPLCに応じた待機・タイムアウト設計を行う。

### D. オシロスコープ (`oscilloscope`)
- **Single取り込み完了判定**: `*OPC?` ではなく `query_acq_state` ポーリングが必要な機種では専用メソッドを用意してポーリングする。
- **計測不可時の異常値（センチネル値）**: `9.9E37` 等が返る可能性がある場合、取得値の妥当性チェック（例: `if not math.isfinite(val) or abs(val) > 1e30:`）を実装し、コメントにセンチネル値対策であることを明記する。
- **表示ON前提**: 自動計測するチャンネルは事前設定で `set_ch_display(ch=..., state="ON")` を呼ぶ。

---

## 3. `main.py` の配置ルールと `device/` のインポート

スキルに特定のパッケージ名（プロジェクト固有のディレクトリ名）をハードコードしてはいけません。以下の手順で汎用的に配置します。

1. プロジェクトに `src/<任意パッケージ名>/` が存在し、`pyproject.toml` 等でそこがメインパッケージになっている場合:
   - `src/<任意パッケージ名>/main.py`（またはユーザーが指定したファイル）に配置する。
   - `templates/example.py` の `_find_project_root()` によりプロジェクトルートを動的に解決して `sys.path` に追加すれば、ルート直下の `device/` を編集設定なしでも確実に `import` できる。
2. `src/` 構成でないフラットなリポジトリの場合:
   - プロジェクトルート直下の `main.py` に配置する。
