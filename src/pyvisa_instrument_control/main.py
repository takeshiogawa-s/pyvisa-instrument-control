"""RIGOL MSO5074 CH1 (10X / ACカップリング / 20 mV/div) 設定＆PC PNG 保存スクリプト。"""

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


def capture_ch1_png(
    output_path: Path,
    bench_path: Path | None = None,
    settle_s: float = 0.3,
) -> Path:
    """CH1 を 10X・有効・ACカップリング・20 mV/div に設定し、画面を PC に PNG 保存する。"""
    resolved_bench = bench_path or (PROJECT_ROOT / "instruments" / "bench.yaml")
    device_classes = {"scope1": RigolMso5074}

    # __enter__ で *IDN? 接続検証を実施（失敗時は即中断）
    # __exit__ で正常終了・例外・KeyboardInterrupt 時に shutdown_priority 順で安全停止 (:SYST:LOCK OFF)
    with InstrumentBench(resolved_bench, device_classes=device_classes) as bench:
        scope = bench.get("scope1")
        assert isinstance(scope, RigolMso5074)

        # [quirks] プローブ比変更で垂直スケール範囲が変わるため、必ず 10X 設定を先に実施する
        scope.set_ch_probe(ch=1, atten=10)
        scope.set_ch_display(ch=1, state="ON")
        scope.set_ch_coupling(ch=1, coupling="AC")
        # 20 mV/div = 0.02 V/div（[quirks] デフォルト単位 V の数値のみ送信）
        scope.set_ch_scale(ch=1, volts_per_div=0.02)

        # チャンネル設定変更後の画面描画更新を待機
        if settle_s > 0:
            time.sleep(settle_s)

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
        description="MSO5074 CH1 (10X / AC / 20 mV/div) 設定と PC への PNG スクリーンショット保存"
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=PROJECT_ROOT / "output" / "scope1_ch1_ac_20mv.png",
        help="保存先 PNG ファイルパス",
    )
    args = parser.parse_args(argv)

    try:
        capture_ch1_png(output_path=args.output)
    except KeyboardInterrupt:
        logger.warning("ユーザー割り込み (Ctrl+C) により安全停止を実行して終了しました。")
    except Exception:
        logger.exception("処理中にエラーが発生したため安全停止を実行して終了しました。")
        raise


if __name__ == "__main__":
    main()
