"""複数台計測器制御メインスクリプトのテンプレート。

配置場所:
- src/<package>/ 構成の場合: src/<package>/main.py
- フラット構成の場合: <project_root>/main.py

どの配置でもプロジェクトルート直下の `device/` と `instruments/bench.yaml` を
参照できるよう、起動時にプロジェクトルートを探索します。
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path


def _find_project_root(start: Path) -> Path:
    """instruments/bench.yaml が存在するプロジェクトルートを上位ディレクトリから探索する。"""
    for candidate in (start, *start.parents):
        if (candidate / "instruments" / "bench.yaml").is_file():
            return candidate
    raise FileNotFoundError(
        "プロジェクトルートが見つかりません (instruments/bench.yaml が存在しません)。"
    )


PROJECT_ROOT = _find_project_root(Path(__file__).resolve().parent)
# src/<package>/main.py からルート直下の device/ を直接実行でも import できるようにする
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from device.base import InstrumentBench  # noqa: E402
# 例: 生成した機器クラスをインポートする
# from device.siglent_spd4323x import SiglentSpd4323x
# from device.rigol_mso5074 import RigolMso5074


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    bench_path = PROJECT_ROOT / "instruments" / "bench.yaml"

    # 論理名 または instrument.id をキーにして生成済みデバイスクラスを登録する
    device_classes = {
        # "power_supply1": SiglentSpd4323x,
        # "scope1": RigolMso5074,
    }

    try:
        # __enter__ で全台接続 & *IDN? 検証を実施（1台でも失敗すれば即中断）
        # __exit__ で正常終了 / 例外 / KeyboardInterrupt のいずれでも shutdown_priority 順に安全停止
        with InstrumentBench(bench_path, device_classes=device_classes) as bench:
            _ = bench
            # 1. bench.get("<logical_name>") で論理名経由で機器を取得する（VISAアドレス直書き禁止）
            # psu = bench.get("power_supply1")
            # scope = bench.get("scope1")
            #
            # 2. 測定シーケンスを実行する
            # ...
            #
            # 3. 必要に応じて機器エラーキューを確認する
            # errors = bench.check_all_errors(raise_on_error=True)
    except KeyboardInterrupt:
        logging.warning("ユーザー割り込み (Ctrl+C) により安全停止を実行して終了しました。")
    except Exception:
        logging.exception("測定中にエラーが発生したため安全停止を実行して終了しました。")
        raise


if __name__ == "__main__":
    main()
