
# path Sobol の AVX2 8標本評価

既存 pathSobol の整数演算を8レーンで実行し、28次元、256標本、128画素を生成した。
固定した画素キーと次元で8連続の標本番号を処理する。全917,504値を
スカラー実装と照合し、完全一致を確認した。

Windows x64、Core i5-13600KF、MSVC Release /O2 /arch:AVX2。
9組を交互順で実行した中央値は scalar 6.849 ms、AVX2 2.156 ms、
対応比の中央値は3.18倍。配列への書き込みを含む。
[測定](measurements/sobol-packet.json)。

全次元を使う理想的な連続バッチの測定である。実際の経路では分岐により
必要な次元が異なり、未使用標本の生成やキャッシュ管理が追加される。
レンダラー全体の高速化はこの値からは判断できない。AVX2 対応 x64 が必要。

Visual Studio x64 開発者 PowerShell で再現する。

~~~powershell
cl /nologo /O2 /arch:AVX2 /std:c++17 /EHsc /Iinclude tools/sobol_packet_probe.cpp /Fo:out/sobol_packet_probe.obj /Fe:out/sobol_packet_probe.exe
./out/sobol_packet_probe.exe
~~~
