"""RIGOL MSO5074 デジタルオシロスコープ用ラッパークラス。

参照プロファイル: instruments/rigol_mso5074.yaml
"""

from __future__ import annotations

import math
import struct
import time
import zlib
from pathlib import Path
from typing import Any

from device.base import BaseInstrument, InstrumentError, ParameterValidationError


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    """PNGチャンク（長さ + タイプ + データ + CRC32）を組み立てる。"""
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def _bmp_to_png(bmp_bytes: bytes) -> bytes:
    """非圧縮 24-bit/32-bit BMP (BI_RGB) を標準ライブラリのみで PNG に変換する。"""
    if len(bmp_bytes) < 54 or bmp_bytes[:2] != b"BM":
        raise InstrumentError("BMPヘッダ (BM) が不正なため PNG 変換できません。")

    pixel_offset = struct.unpack_from("<I", bmp_bytes, 10)[0]
    dib_size = struct.unpack_from("<I", bmp_bytes, 14)[0]
    if dib_size < 40 or 14 + dib_size > len(bmp_bytes):
        raise InstrumentError(f"未対応の BMP DIB ヘッダサイズです: {dib_size}")

    width, height_signed, planes, bpp, compression = struct.unpack_from(
        "<iiHHI", bmp_bytes, 18
    )
    if width <= 0 or height_signed == 0:
        raise InstrumentError(
            f"BMP の画像サイズが不正です: width={width}, height={height_signed}"
        )
    if planes != 1 or compression != 0 or bpp not in (24, 32):
        raise InstrumentError(
            f"未対応の BMP 形式です (planes={planes}, bpp={bpp}, compression={compression})。"
        )

    height = abs(height_signed)
    top_down = height_signed < 0
    row_stride = ((width * bpp + 31) // 32) * 4
    if pixel_offset + row_stride * height > len(bmp_bytes):
        raise InstrumentError("BMP ピクセルデータが途中で切れています。")

    # 32-bit BI_RGB BMP は 4 バイト目が 0 埋めの場合があるため 24-bit RGB (color_type=2) に正規化する
    step = bpp // 8
    raw_scanlines = bytearray()
    row_indices = range(height) if top_down else range(height - 1, -1, -1)
    for y in row_indices:
        row_start = pixel_offset + y * row_stride
        row = bmp_bytes[row_start : row_start + width * step]
        rgb = bytearray(width * 3)
        rgb[0::3] = row[2::step]
        rgb[1::3] = row[1::step]
        rgb[2::3] = row[0::step]
        raw_scanlines.append(0)  # PNG filter type 0 (None)
        raw_scanlines.extend(rgb)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw_scanlines))
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


class RigolMso5074(BaseInstrument):
    """RIGOL MSO5074 (70 MHz, 4ch) 制御クラス。

    rigol_mso5074.yaml の quirks をコードとコメントに反映している。
    """

    EXPECTED_PROFILE_ID = "rigol_mso5074"

    # [quirks] 計測不可時の異常値（センチネル値: 例 9.9E37）判定しきい値
    _SENTINEL_ABS_LIMIT = 1.0e30
    # [quirks] 1X 時仕様範囲: 500 uV/div ～ 10 V/div（プローブ比に応じて変化）
    _BASE_MIN_SCALE_V = 5.0e-4
    _BASE_MAX_SCALE_V = 10.0

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # [quirks] 各チャンネルのプローブ倍率（初期想定 1X）を追跡して set_ch_scale 範囲チェックに使う
        self._probe_ratios: dict[int, float] = {ch: 1.0 for ch in range(1, 5)}

    def set_ch_display(self, ch: int, state: str) -> None:
        """チャンネル表示の ON/OFF を切り替える（自動計測ソースには表示 ON が必須）。"""
        self.send_command("set_ch_display", ch=ch, state=state)

    def set_ch_offset(self, ch: int, offset_v: float) -> None:
        """チャンネルの垂直オフセット [V] を設定する。

        [quirks] 数値パラメータに単位文字列を付与しない（デフォルト単位 V の数値のみ送信）。
        [quirks] 設定可能範囲は垂直スケール依存（1X時: 1〜50mV/divで±1V、
        51〜260mV/divで±30V、265mV/div〜1V/divで±100V）。
        """
        self.send_command("set_ch_offset", ch=ch, offset=offset_v)

    def set_ch_probe(self, ch: int, atten: int | float) -> None:
        """チャンネルのプローブ減衰比を設定する（垂直スケール設定より先に呼ぶこと）。

        [quirks] プローブ倍率を変更すると :CHAN<n>:SCAL の設定可能範囲が変化するため、
        設定した倍率をインスタンス側で保持し set_ch_scale の範囲チェックに反映する。
        """
        self.send_command("set_ch_probe", ch=ch, atten=atten)
        self._probe_ratios[ch] = float(atten)

    def set_ch_coupling(self, ch: int, coupling: str) -> None:
        """チャンネル入力カップリング (DC / AC / GND) を設定する。"""
        self.send_command("set_ch_coupling", ch=ch, coupling=coupling)

    def set_ch_scale(self, ch: int, volts_per_div: float) -> None:
        """チャンネルの垂直スケール [V/div] を設定する。

        [quirks] 数値パラメータに単位文字列を付与しない（デフォルト単位 V の数値のみ送信）。
        [quirks] デフォルト（VERNier OFF）では 1-2-5 ステップに丸められる。
        [quirks] 1X 時 500 uV〜10 V/div、プローブ倍率に応じて下限・上限がスケーリングされる。
        """
        probe = self._probe_ratios.get(ch, 1.0)
        min_scale = self._BASE_MIN_SCALE_V * probe
        max_scale = self._BASE_MAX_SCALE_V * probe
        if volts_per_div < min_scale or volts_per_div > max_scale:
            raise ParameterValidationError(
                f"[{self.logical_name}] CH{ch} (probe={probe:g}X) の垂直スケール "
                f"{volts_per_div} V/div は許容範囲 [{min_scale:g}, {max_scale:g}] V/div 外です。"
            )
        self.send_command("set_ch_scale", ch=ch, volts_per_div=volts_per_div)

    def set_timebase(self, sec_per_div: float) -> None:
        """メイン時間軸スケール [s/div] を設定する（YT: 5ns〜1000s/div、単位文字列禁止）。"""
        self.send_command("set_timebase", sec_per_div=sec_per_div)

    def run(self) -> None:
        """波形取り込みを開始する (:RUN)。"""
        self.send_command("run")

    def stop(self) -> None:
        """波形取り込みを停止する (:STOP)。"""
        self.send_command("stop")

    def query_acq_state(self) -> str:
        """現在のトリガ／取り込み状態 (:TRIG:STAT?) を返す（TD, WAIT, RUN, AUTO, STOP）。"""
        return str(self.query_command("query_acq_state")).strip().upper()

    def wait_stopped(
        self,
        timeout_s: float = 5.0,
        poll_interval_s: float = 0.05,
    ) -> None:
        """取り込み状態が STOP になるまで query_acq_state (:TRIG:STAT?) をポーリングする。

        [quirks] MSO5000 は *OPC? が未完了時に 0 を返し *WAI もダミーで機能しないため、
        :TRIG:STAT? をポーリングして 'STOP' への遷移を確認する。
        """
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if self.query_acq_state() == "STOP":
                return
            time.sleep(poll_interval_s)
        raise InstrumentError(
            f"[{self.logical_name}] 取り込み停止 (STOP) 待ちがタイムアウトしました ({timeout_s} s)。"
        )

    def wait_single_complete(
        self,
        timeout_s: float = 10.0,
        poll_interval_s: float = 0.05,
    ) -> None:
        """Single 取り込みを実行し、完了までポーリング待機する。

        [quirks] :SING 後に *OPC? / *WAI を使わず query_acq_state (:TRIG:STAT?) で 'STOP' を待つ。
        """
        self.send_command("single_acquire")
        self.wait_stopped(timeout_s=timeout_s, poll_interval_s=poll_interval_s)

    def measure_scalar(self, cmd_name: str, ch: int) -> float:
        """スカラー自動計測クエリを実行し、異常値（センチネル値）を検証して返す。

        [quirks] 波形クリップ・画面外・トリガ未成立時に 9.9E37 等の異常値が返るため、
        abs(val) > 1e30 または非有限値の場合は InstrumentError とする。
        """
        val = float(self.query_command(cmd_name, ch=ch))
        if not math.isfinite(val) or abs(val) > self._SENTINEL_ABS_LIMIT:
            raise InstrumentError(
                f"[{self.logical_name}] '{cmd_name}' CH{ch} が計測不可の異常値 "
                f"(センチネル値) を返しました: {val!r}"
            )
        return val

    def capture_screen_bmp(self) -> bytes:
        """画面スクリーンショットを :DISP:DATA? で取得し、BMP バイト列を返す。

        [quirks] :DISP:DATA? は .bmp 形式の IEEE 488.2 バイナリブロックを返し（p.2-64）、
        VXI-11 (::INSTR) 接続では末尾 \\n なしの EOI 終端となるため expect_termination: false で取得する。
        """
        bmp_bytes = self.query_binary_command("query_display_data")
        if len(bmp_bytes) < 54 or bmp_bytes[:2] != b"BM":
            raise InstrumentError(
                f"[{self.logical_name}] :DISP:DATA? の応答が有効な BMP 形式ではありません。"
            )
        return bmp_bytes

    def save_screenshot_bmp(self, output_path: str | Path) -> Path:
        """画面スクリーンショットを取得し、PC 上へ BMP ファイルとして保存する。"""
        bmp_bytes = self.capture_screen_bmp()
        dest = Path(output_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(bmp_bytes)
        return dest

    def save_screenshot_png(self, output_path: str | Path) -> Path:
        """画面スクリーンショットを取得し、PC 上へ PNG ファイルとして保存する。

        [quirks] 本体 :DISP:DATA? は .bmp 形式のみ返すため、PC 側で PNG へ変換して保存する。
        """
        bmp_bytes = self.capture_screen_bmp()
        png_bytes = _bmp_to_png(bmp_bytes)
        dest = Path(output_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(png_bytes)
        return dest
