# 計測器制御用スキルpyvisa-coderの設計
pyvisaを使用して計測器を制御するためのPythonコーディングを行うSkills

# 主な仕様
・計測器仕様、SCPI命令が記載されたYAMLファイルを参照しコーディングを行う
・YAMLはinstrument-profile-builderスキルで生成するのでこのSkillsには含めない
・YAMLはinstrumentsフォルダ配下に置かれたものを参照する
・計測器は単体ではなく複数前提
・使用する計測器はbench.yamlを参照

# 作業ワークフロー
1. ユーザーは/pyvisa-coderを呼び出す
2. /pyvisa-coderはユーザーから使用する測定機器を聞き出す
3. /pyvisa-coderはtemplate内にあるbench_config.yamlを参考にbench.yamlを生成する
bench.yamlは/instrumentsフォルダ内に生成すること
このとき計測器仕様が書かれたYAMLが/instrumentsフォルダに格納しておくこと(ない場合はユーザーに計測器のYAMLがない胸を必ず伝える)
4. /pyvisa-coderは、bench.yamlから使用する計測器のyamlを読みに行き、SCPI仕様を把握する。
次にinstruments-template.pyを継承し計測器のクラスを作成しそれをコーディングする。
コードは必ず/deviceフォルダ内に生成すること。

# 必須アーキテクチャ規約
1. 通信開始前にIDN?ですべての機器と通信ができるか確認できることを確認する。応答がない機器がある場合には、コードを前に進めないこと
2. Pythonコード内に VISA アドレス（`TCPIP0::...`, `USB0::...` 等）を直接ハードコードしない。必ず `bench.yaml` の論理名経由で取得する
3. 機器YAMLの `min`/`max`/`enum` 制約チェックを必ず行うこと
4. プロファイルに未定義のSCPIコマンドがある場合、憶測では書かないこと。(ユーザーにyamlプロファイルを更新することを促す)
5. 安全終了と操作順序は`shutdown_priority:`を準拠すること
測定ループ内で `KeyboardInterrupt` や通信例外が起きても、`with` ブロックの `__exit__` により必ず安全停止が走る構造を維持する。
6. 読み込んだ各機器YAMLの `quirks` セクションに記載された注意事項（安定待ち `time.sleep(...)`、コマンド順序、モード切替前の入力OFF要件、オシロのSingle完了待ち方式、計測不可時のセンチネル値 `9.9E37` 等）を、コードとコメントの両方に必ず反映する。
7. 


# templateに記載するもの
- bench_config.yaml : 
- instruments-template.py : 計測器ごとのAPI指標を示したクラステンプレート
- example.py : main.pyのテンプレート