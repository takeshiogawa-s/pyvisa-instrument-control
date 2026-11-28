"""PyVISA 複数台計測器制御のための共通基底クラスおよびベンチ管理テンプレート。

`device/base.py` として配置し、各計測器クラス (`device/<instrument_id>.py`) が
`BaseInstrument` を継承して利用することを想定しています。
"""

from __future__ import annotations

import logging
import math
import re
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pyvisa
import yaml

logger = logging.getLogger(__name__)


class InstrumentError(Exception):
    """計測器制御に関する基底例外。"""


class InstrumentConnectionError(InstrumentError):
    """VISA接続または通信確立に失敗した場合の例外。"""


class IdnVerificationError(InstrumentConnectionError):
    """*IDN? 応答が取得できない、または期待機種と一致しない場合の例外。"""


class CommandNotSupportedError(InstrumentError):
    """プロファイルYAMLに未定義または scpi: null のコマンドを呼び出した場合の例外。"""


class ParameterValidationError(InstrumentError):
    """コマンド引数がプロファイルYAMLの型・min/max・enum制約に違反した場合の例外。"""


class CommandVerifyError(InstrumentError):
    """設定コマンド送信後のリードバック検証 (verify) に失敗した場合の例外。"""


class InstrumentDeviceError(InstrumentError):
    """計測器側のエラーキュー (error_query) からエラーが報告された場合の例外。"""


class BaseInstrument:
    """機器プロファイルYAMLをロードして安全に制御する計測器ラッパー基底クラス。"""

    # サブクラス側で対象プロファイルの instrument.id を固定したい場合に指定する
    EXPECTED_PROFILE_ID: str | None = None

    def __init__(
        self,
        logical_name: str,
        address: str,
        profile_path: str | Path,
        resource_manager: pyvisa.ResourceManager,
    ) -> None:
        self._logical_name = logical_name
        self._address = address
        self._profile_path = Path(profile_path)
        self._rm = resource_manager
        self._resource: Any = None
        self._idn_response: str | None = None

        if not self._profile_path.exists():
            raise FileNotFoundError(
                f"機器プロファイルYAMLが見つかりません: {self._profile_path}"
            )

        with self._profile_path.open("r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh)

        if not isinstance(data, dict):
            raise InstrumentError(
                f"機器プロファイルYAMLの形式が不正です: {self._profile_path}"
            )

        self._profile: dict[str, Any] = data
        self._instrument_meta: dict[str, Any] = data.get("instrument") or {}
        self._safety: dict[str, Any] = data.get("safety") or {}
        self._commands: dict[str, Any] = data.get("commands") or {}
        self._extra_commands: dict[str, Any] = data.get("extra_commands") or {}
        self._quirks: list[str] = list(data.get("quirks") or [])

        if (
            self.EXPECTED_PROFILE_ID is not None
            and self.profile_id != self.EXPECTED_PROFILE_ID
        ):
            raise InstrumentError(
                f"[{self._logical_name}] プロファイルID不一致: "
                f"expected={self.EXPECTED_PROFILE_ID!r}, actual={self.profile_id!r}"
            )

    @property
    def logical_name(self) -> str:
        return self._logical_name

    @property
    def address(self) -> str:
        return self._address

    @property
    def profile_id(self) -> str:
        return str(self._instrument_meta.get("id", ""))

    @property
    def category(self) -> str:
        return str(self._instrument_meta.get("category", ""))

    @property
    def shutdown_priority(self) -> int:
        raw = self._safety.get("shutdown_priority", 100)
        return int(raw)

    @property
    def quirks(self) -> list[str]:
        return list(self._quirks)

    @property
    def idn_response(self) -> str | None:
        return self._idn_response

    @property
    def resource(self) -> Any:
        if self._resource is None:
            raise InstrumentConnectionError(
                f"[{self._logical_name}] 未接続状態でリソースへアクセスしました。"
            )
        return self._resource

    def connect(self) -> None:
        """VISAリソースを開き、comm_defaults を適用する。"""
        try:
            res = self._rm.open_resource(self._address)
        except Exception as exc:
            raise InstrumentConnectionError(
                f"[{self._logical_name}] VISA接続に失敗しました ({self._address}): {exc}"
            ) from exc

        comm = self._instrument_meta.get("comm_defaults") or {}
        if "read_termination" in comm and comm["read_termination"] is not None:
            res.read_termination = comm["read_termination"]
        if "write_termination" in comm and comm["write_termination"] is not None:
            res.write_termination = comm["write_termination"]
        if "timeout_ms" in comm and comm["timeout_ms"] is not None:
            res.timeout = int(comm["timeout_ms"])

        self._resource = res
        logger.info(
            "[%s] 接続完了 (profile=%s, address=%s)",
            self._logical_name,
            self.profile_id,
            self._address,
        )

    def verify_idn(self) -> str:
        """*IDN? を送信し、応答および idn_expected_regex との一致を検証する。"""
        try:
            resp = str(self.resource.query("*IDN?")).strip()
        except Exception as exc:
            raise IdnVerificationError(
                f"[{self._logical_name}] *IDN? の応答取得に失敗しました: {exc}"
            ) from exc

        if not resp:
            raise IdnVerificationError(
                f"[{self._logical_name}] *IDN? の応答が空でした。"
            )

        expected_regex = self._instrument_meta.get("idn_expected_regex")
        if expected_regex and not re.search(str(expected_regex), resp):
            raise IdnVerificationError(
                f"[{self._logical_name}] *IDN? 不一致: "
                f"pattern={expected_regex!r}, actual={resp!r}"
            )

        self._idn_response = resp
        logger.info("[%s] *IDN? 検証OK: %s", self._logical_name, resp)
        return resp

    def _get_command_spec(self, cmd_name: str) -> dict[str, Any]:
        """commands / extra_commands から定義を取得し、未定義や scpi: null を拒否する。"""
        spec = self._commands.get(cmd_name)
        if spec is None:
            spec = self._extra_commands.get(cmd_name)

        if spec is None:
            raise CommandNotSupportedError(
                f"[{self._logical_name}] コマンド '{cmd_name}' はプロファイル "
                f"({self._profile_path.name}) に定義されていません。"
                "推測で送信せず、機器プロファイルYAMLを更新してください。"
            )

        scpi = spec.get("scpi")
        if scpi is None or (isinstance(scpi, str) and not scpi.strip()):
            raise CommandNotSupportedError(
                f"[{self._logical_name}] コマンド '{cmd_name}' はプロファイル "
                f"({self._profile_path.name}) で scpi: null（未対応/未確認）です。"
                "推測で送信せず、機器プロファイルYAMLを更新してください。"
            )

        return spec

    def _validate_params(
        self,
        cmd_name: str,
        spec: dict[str, Any],
        kwargs: dict[str, Any],
    ) -> dict[str, Any]:
        """YAML定義の型・default・min/max・enum を送信前に検証する。"""
        param_defs: dict[str, Any] = spec.get("params") or {}

        unknown_keys = set(kwargs.keys()) - set(param_defs.keys())
        if unknown_keys:
            raise ParameterValidationError(
                f"[{self._logical_name}] '{cmd_name}' に未定義のパラメータが渡されました: "
                f"{sorted(unknown_keys)}"
            )

        validated: dict[str, Any] = {}
        for name, rules in param_defs.items():
            rules = rules or {}
            if name in kwargs and kwargs[name] is not None:
                val = kwargs[name]
            elif "default" in rules:
                val = rules["default"]
            else:
                raise ParameterValidationError(
                    f"[{self._logical_name}] '{cmd_name}' の必須パラメータ '{name}' が未指定です。"
                )

            param_type = rules.get("type")

            if param_type == "enum" or "values" in rules:
                allowed = list(rules.get("values") or [])
                val = self._match_enum_value(cmd_name, name, val, allowed)
            elif param_type == "int":
                if isinstance(val, bool) or not isinstance(val, int):
                    raise ParameterValidationError(
                        f"[{self._logical_name}] '{cmd_name}.{name}' は int が必要です "
                        f"(actual={type(val).__name__}: {val!r})"
                    )
            elif param_type == "float":
                if isinstance(val, bool) or not isinstance(val, (int, float)):
                    raise ParameterValidationError(
                        f"[{self._logical_name}] '{cmd_name}.{name}' は float が必要です "
                        f"(actual={type(val).__name__}: {val!r})"
                    )
                val = float(val)
                if not math.isfinite(val):
                    raise ParameterValidationError(
                        f"[{self._logical_name}] '{cmd_name}.{name}' は有限値が必要です "
                        f"(actual={val!r})"
                    )
            elif param_type == "str":
                if not isinstance(val, str):
                    raise ParameterValidationError(
                        f"[{self._logical_name}] '{cmd_name}.{name}' は str が必要です "
                        f"(actual={type(val).__name__}: {val!r})"
                    )

            min_val = rules.get("min")
            max_val = rules.get("max")
            if min_val is not None and isinstance(val, (int, float)) and not isinstance(val, bool):
                if val < min_val:
                    raise ParameterValidationError(
                        f"[{self._logical_name}] '{cmd_name}.{name}'={val} が下限 "
                        f"min={min_val} を下回っています。"
                    )
            if max_val is not None and isinstance(val, (int, float)) and not isinstance(val, bool):
                if val > max_val:
                    raise ParameterValidationError(
                        f"[{self._logical_name}] '{cmd_name}.{name}'={val} が上限 "
                        f"max={max_val} を上回っています。"
                    )

            validated[name] = val

        return validated

    def _match_enum_value(
        self,
        cmd_name: str,
        param_name: str,
        val: Any,
        allowed: list[Any],
    ) -> Any:
        """enum 候補と照合する（bool と 0/1 の誤一致を防ぎつつ int/float 等価を許容）。"""
        for candidate in allowed:
            if isinstance(val, bool) != isinstance(candidate, bool):
                continue
            if val == candidate:
                return candidate
        raise ParameterValidationError(
            f"[{self._logical_name}] '{cmd_name}.{param_name}'={val!r} は許容値 "
            f"{allowed!r} に含まれません。"
        )

    @contextmanager
    def _temporary_timeout(self, timeout_override_ms: int | None) -> Iterator[None]:
        """timeout_override_ms が指定されている場合のみ一時的にタイムアウトを変更する。"""
        if timeout_override_ms is None:
            yield
            return

        res = self.resource
        prev_timeout = getattr(res, "timeout", None)
        res.timeout = int(timeout_override_ms)
        try:
            yield
        finally:
            if prev_timeout is not None:
                res.timeout = prev_timeout

    def send_command(
        self,
        cmd_name: str,
        *,
        verify: bool = True,
        **kwargs: Any,
    ) -> None:
        """プロファイル定義に基づき検証・送信・OPC待機・verify照合を行う。"""
        spec = self._get_command_spec(cmd_name)
        params = self._validate_params(cmd_name, spec, kwargs)
        scpi = str(spec["scpi"]).format(**params)

        timeout_override = spec.get("timeout_override_ms")
        with self._temporary_timeout(timeout_override):
            logger.debug("[%s] WRITE %s -> %s", self._logical_name, cmd_name, scpi)
            self.resource.write(scpi)
            if spec.get("needs_opc"):
                self.resource.query("*OPC?")

        if verify and spec.get("verify"):
            self._verify_setting(cmd_name, spec, params)

    def _verify_setting(
        self,
        cmd_name: str,
        spec: dict[str, Any],
        params: dict[str, Any],
    ) -> None:
        """コマンド定義の verify ブロックに従って設定後リードバック検証を行う。"""
        verify_spec: dict[str, Any] = spec.get("verify") or {}
        verify_scpi = verify_spec.get("scpi")
        if verify_scpi is None or (isinstance(verify_scpi, str) and not verify_scpi.strip()):
            return

        delay_ms = verify_spec.get("delay_ms")
        if delay_ms:
            time.sleep(float(delay_ms) / 1000.0)

        query_str = str(verify_scpi).format(**params)
        timeout_override = verify_spec.get("timeout_override_ms") or spec.get(
            "timeout_override_ms"
        )
        with self._temporary_timeout(timeout_override):
            raw_resp = str(self.resource.query(query_str)).strip()

        param_name = verify_spec.get("param")
        if not param_name or param_name not in params:
            raise CommandVerifyError(
                f"[{self._logical_name}] '{cmd_name}' の verify.param={param_name!r} が不正です。"
            )
        expected = params[param_name]

        value_map: dict[str, Any] | None = verify_spec.get("map")
        if value_map:
            expected_key = str(expected)
            allowed_tokens = value_map.get(expected_key)
            if allowed_tokens is None:
                for map_key, tokens in value_map.items():
                    if str(map_key).strip().upper() == expected_key.strip().upper():
                        allowed_tokens = tokens
                        break
            if allowed_tokens is None:
                raise CommandVerifyError(
                    f"[{self._logical_name}] '{cmd_name}' の verify.map に "
                    f"{expected_key!r} が定義されていません。"
                )
            normalized_allowed = {str(tok).strip().upper() for tok in allowed_tokens}
            if raw_resp.strip().upper() not in normalized_allowed:
                raise CommandVerifyError(
                    f"[{self._logical_name}] '{cmd_name}' verify失敗: "
                    f"expected={expected!r} (allowed={sorted(normalized_allowed)}), "
                    f"actual={raw_resp!r}"
                )
            return

        verify_type = verify_spec.get("type")
        is_numeric = (
            verify_type in ("float", "int")
            or "rel_tol" in verify_spec
            or "abs_tol" in verify_spec
            or (isinstance(expected, (int, float)) and not isinstance(expected, bool))
        )
        if is_numeric:
            try:
                actual_num = float(raw_resp)
                expected_num = float(expected)
            except (TypeError, ValueError) as exc:
                raise CommandVerifyError(
                    f"[{self._logical_name}] '{cmd_name}' verify数値変換失敗: "
                    f"expected={expected!r}, actual={raw_resp!r}"
                ) from exc

            default_rel = 0.0 if verify_type == "int" else 1.0e-3
            default_abs = 1.0e-6 if verify_type == "int" else 0.0
            rel_tol = float(verify_spec.get("rel_tol", default_rel))
            abs_tol = float(verify_spec.get("abs_tol", default_abs))
            if not math.isclose(actual_num, expected_num, rel_tol=rel_tol, abs_tol=abs_tol):
                raise CommandVerifyError(
                    f"[{self._logical_name}] '{cmd_name}' verify不一致: "
                    f"expected={expected_num}, actual={actual_num} "
                    f"(rel_tol={rel_tol}, abs_tol={abs_tol})"
                )
            return

        if raw_resp.strip().upper() != str(expected).strip().upper():
            raise CommandVerifyError(
                f"[{self._logical_name}] '{cmd_name}' verify不一致: "
                f"expected={expected!r}, actual={raw_resp!r}"
            )

    def query_command(self, cmd_name: str, **kwargs: Any) -> Any:
        """プロファイル定義に基づきクエリを送信し、returns.type に従って変換して返す。"""
        spec = self._get_command_spec(cmd_name)
        params = self._validate_params(cmd_name, spec, kwargs)
        scpi = str(spec["scpi"]).format(**params)

        timeout_override = spec.get("timeout_override_ms")
        with self._temporary_timeout(timeout_override):
            logger.debug("[%s] QUERY %s -> %s", self._logical_name, cmd_name, scpi)
            raw_resp = str(self.resource.query(scpi)).strip()

        returns_spec = spec.get("returns") or {}
        ret_type = returns_spec.get("type", "str")
        if ret_type == "float":
            return float(raw_resp)
        if ret_type == "int":
            return int(float(raw_resp))
        return raw_resp

    def query_binary_command(self, cmd_name: str, **kwargs: Any) -> bytes:
        """プロファイル定義に基づき IEEE 488.2 バイナリブロッククエリを実行し bytes を返す。"""
        spec = self._get_command_spec(cmd_name)
        params = self._validate_params(cmd_name, spec, kwargs)
        scpi = str(spec["scpi"]).format(**params)

        timeout_override = spec.get("timeout_override_ms")
        # VXI-11 / USB-TMC ではバイナリブロック末尾に read_termination (\n) が付かず EOI で終わることが多いため False を既定とする
        expect_termination = bool(spec.get("expect_termination", False))
        with self._temporary_timeout(timeout_override):
            logger.debug("[%s] QUERY BINARY %s -> %s", self._logical_name, cmd_name, scpi)
            payload = bytes(
                self.resource.query_binary_values(
                    scpi,
                    datatype="B",
                    container=bytes,
                    expect_termination=expect_termination,
                )
            )

        if not payload:
            raise InstrumentError(
                f"[{self._logical_name}] '{cmd_name}' のバイナリ応答が空でした。"
            )
        return payload

    def check_errors(
        self,
        *,
        raise_on_error: bool = False,
        max_reads: int = 20,
    ) -> list[str]:
        """safety.error_query を用いて機器エラーキューを確認する。null の場合はスキップする。"""
        error_query = self._safety.get("error_query")
        if not error_query:
            return []

        errors: list[str] = []
        for _ in range(max_reads):
            resp = str(self.resource.query(str(error_query))).strip()
            if not resp or re.match(r"^[+-]?0(\s*,|$)", resp):
                break
            errors.append(resp)

        if errors and raise_on_error:
            raise InstrumentDeviceError(
                f"[{self._logical_name}] 機器エラー検出: {errors}"
            )
        return errors

    def safe_shutdown(self) -> list[Exception]:
        """safety.safe_state_commands を順番に実行する（途中で失敗しても残りを継続）。"""
        if self._resource is None:
            return []

        failures: list[Exception] = []
        commands = list(self._safety.get("safe_state_commands") or [])
        for cmd in commands:
            try:
                logger.info("[%s] SAFE SHUTDOWN: %s", self._logical_name, cmd)
                self._resource.write(str(cmd))
            except Exception as exc:
                logger.error(
                    "[%s] 安全停止コマンド '%s' の送信に失敗: %s",
                    self._logical_name,
                    cmd,
                    exc,
                )
                failures.append(exc)
        return failures

    def close(self) -> None:
        """VISAリソースを安全にクローズする。"""
        if self._resource is None:
            return
        try:
            self._resource.close()
        except Exception as exc:
            logger.warning("[%s] クローズ時に例外が発生しました: %s", self._logical_name, exc)
        finally:
            self._resource = None


class InstrumentBench:
    """bench.yaml に基づき複数台の計測器を一括接続・*IDN?検証・優先順安全停止する管理クラス。"""

    def __init__(
        self,
        bench_config_path: str | Path,
        device_classes: Mapping[str, type[BaseInstrument]],
        instruments_dir: str | Path | None = None,
    ) -> None:
        self._bench_config_path = Path(bench_config_path)
        self._instruments_dir = (
            Path(instruments_dir)
            if instruments_dir is not None
            else self._bench_config_path.resolve().parent
        )
        self._device_classes = dict(device_classes)
        self._rm: pyvisa.ResourceManager | None = None
        self._devices: dict[str, BaseInstrument] = {}

    @property
    def devices(self) -> dict[str, BaseInstrument]:
        return dict(self._devices)

    def get(self, logical_name: str) -> BaseInstrument:
        """論理名から接続済みの計測器インスタンスを取得する。"""
        if logical_name not in self._devices:
            raise KeyError(
                f"論理名 '{logical_name}' はベンチ構成に存在しません。"
                f"利用可能: {list(self._devices.keys())}"
            )
        return self._devices[logical_name]

    def __getitem__(self, logical_name: str) -> BaseInstrument:
        return self.get(logical_name)

    def __enter__(self) -> InstrumentBench:
        if not self._bench_config_path.exists():
            raise FileNotFoundError(
                f"ベンチ設定ファイルが見つかりません: {self._bench_config_path}"
            )

        with self._bench_config_path.open("r", encoding="utf-8") as fh:
            bench_cfg = yaml.safe_load(fh)

        if not isinstance(bench_cfg, dict) or not isinstance(
            bench_cfg.get("instruments"), dict
        ):
            raise InstrumentError(
                f"bench.yaml に 'instruments' セクションがありません: {self._bench_config_path}"
            )

        instruments_cfg: dict[str, Any] = bench_cfg["instruments"]
        if not instruments_cfg:
            raise InstrumentError("bench.yaml の 'instruments' が空です。")

        visa_backend = bench_cfg.get("visa_backend", "")
        self._rm = pyvisa.ResourceManager("" if visa_backend is None else str(visa_backend))

        try:
            for logical_name, entry in instruments_cfg.items():
                if not isinstance(entry, dict):
                    raise InstrumentError(
                        f"bench.yaml の '{logical_name}' エントリが不正です。"
                    )
                address = entry.get("address")
                profile_name = entry.get("profile")
                if not address or not profile_name:
                    raise InstrumentError(
                        f"bench.yaml の '{logical_name}' に address または profile がありません。"
                    )

                profile_path = self._instruments_dir / str(profile_name)
                if not profile_path.exists():
                    raise FileNotFoundError(
                        f"[{logical_name}] 機器プロファイルYAMLが見つかりません: {profile_path}"
                    )

                with profile_path.open("r", encoding="utf-8") as pfh:
                    profile_data = yaml.safe_load(pfh) or {}
                profile_id = str((profile_data.get("instrument") or {}).get("id", ""))

                cls = self._device_classes.get(logical_name) or self._device_classes.get(
                    profile_id
                )
                if cls is None:
                    raise InstrumentError(
                        f"[{logical_name}] 対応するデバイスラッパークラスが "
                        f"device_classes に登録されていません (profile_id={profile_id!r})。"
                    )

                dev = cls(
                    logical_name=logical_name,
                    address=str(address),
                    profile_path=profile_path,
                    resource_manager=self._rm,
                )
                self._devices[logical_name] = dev
                dev.connect()

            # 測定開始前に全台の *IDN? 応答と機種一致を必ず確認する
            for dev in self._devices.values():
                dev.verify_idn()
        except Exception:
            self._close_all_without_shutdown()
            raise

        return self

    def check_all_errors(self, *, raise_on_error: bool = False) -> dict[str, list[str]]:
        """接続中の全機器についてエラーキューを確認する。"""
        results: dict[str, list[str]] = {}
        for name, dev in self._devices.items():
            results[name] = dev.check_errors(raise_on_error=raise_on_error)
        return results

    def _close_all_without_shutdown(self) -> None:
        """接続/IDN検証フェーズでの失敗時に、接続済みリソースをすべて閉じる。"""
        for dev in reversed(list(self._devices.values())):
            dev.close()
        self._devices.clear()
        if self._rm is not None:
            try:
                self._rm.close()
            except Exception as exc:
                logger.warning("ResourceManager クローズ時に例外: %s", exc)
            finally:
                self._rm = None

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        """正常終了・通信例外・KeyboardInterrupt のいずれでも shutdown_priority 昇順で安全停止する。"""
        ordered_devices = sorted(
            self._devices.values(),
            key=lambda dev: (dev.shutdown_priority, dev.logical_name),
        )

        for dev in ordered_devices:
            try:
                dev.safe_shutdown()
            except Exception as exc:
                logger.error(
                    "[%s] safe_shutdown 中に予期しない例外: %s",
                    dev.logical_name,
                    exc,
                )
            finally:
                dev.close()

        self._devices.clear()
        if self._rm is not None:
            try:
                self._rm.close()
            except Exception as exc:
                logger.warning("ResourceManager クローズ時に例外: %s", exc)
            finally:
                self._rm = None
