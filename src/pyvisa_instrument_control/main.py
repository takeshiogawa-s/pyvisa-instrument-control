"""RIGOL MSO5074 CH1/CH2 設定（CH3/CH4 OFF）・STOP・PC 画面保存スクリプト。"""

from __future__ import annotations

import argparse
import logging
import sys
import time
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
from device.rigol_mso5074 import RigolMso5074  # noqa: E402

logger = logging.getLogger(__name__)


def capture_ch1_ch2_stopped_screen(
    output_path: Path,
    bench_path: Path | None = None,
    settle_s: float = 0.3,
) -> Path:
    """CH1(-40 mV)/CH2(0 mV) を有効化、CH3/CH4 を OFF、STOP 後に画面を PC へ PNG 保存する。"""
    resolved_bench = bench_path or (PROJECT_ROOT / "instruments" / "bench.yaml")
    device_classes = {"scope1": RigolMso5074}

    # __enter__ で *IDN? 接続検証を実施（1台でも失敗すれば即中断）
    # __exit__ で正常終了・例外・KeyboardInterrupt 時に shutdown_priority 順で安全停止 (:SYST:LOCK OFF)
    with InstrumentBench(resolved_bench, device_classes=device_classes) as bench:
        scope = bench.get("scope1")
        assert isinstance(scope, RigolMso5074)

        # [quirks] 数値パラメータに単位文字列を付与せず、デフォルト単位 V の数値のみ送信する
        scope.set_ch_display(ch=1, state="ON")
        scope.set_ch_offset(ch=1, offset_v=-0.04)  # -40 mV
        scope.set_ch_display(ch=2, state="ON")
        scope.set_ch_offset(ch=2, offset_v=0.0)    # 0 mV
        scope.set_ch_display(ch=3, state="OFF")
        scope.set_ch_display(ch=4, state="OFF")

        # 画面を STOP し、:TRIG:STAT? ポーリングで停止遷移を確認する ([quirks] *OPC?/*WAI 非使用)
        scope.stop()
        scope.wait_stopped(timeout_s=5.0)

        # STOP 直後の画面描画反映を待機
        if settle_s > 0:
            time.sleep(settle_s)

        # [quirks] :DISP:DATA? (BMP, expect_termination=false) を取得して PC 上で PNG 変換保存
        saved_path = scope.save_screenshot_png(output_path)
        logger.info("オシロスコープ画面を PC に PNG 保存しました: %s", saved_path)

        # [規約7] :SYST:ERR? で機器エラーキューにエラーが残っていないか確認
        bench.check_all_errors(raise_on_error=True)

    return saved_path


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    parser = argparse.ArgumentParser(
        description="MSO5074 CH1(-40mV)/CH2(0mV) ON, CH3/CH4 OFF, STOP, PC 画面保存"
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=PROJECT_ROOT / "output" / "scope1_ch1_ch2_stop.png",
        help="保存先 PNG ファイルパス",
    )
    args = parser.parse_args(argv)

    try:
        capture_ch1_ch2_stopped_screen(output_path=args.output)
    except KeyboardInterrupt:
        logger.warning("ユーザー割り込み (Ctrl+C) により安全停止を実行して終了しました。")
    except Exception:
        logger.exception("処理中にエラーが発生したため安全停止を実行して終了しました。")
        raise


if __name__ == "__main__":
    main()
