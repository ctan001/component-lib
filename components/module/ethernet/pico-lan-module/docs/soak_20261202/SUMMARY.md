# Overnight soak summary — pico_lan.py Rev0.02

- 期間：2026-12-02 12:55 → 2026-12-03 06:16（Jerry 指示結束），Pico 內部計時 62,400 s ≈ 17.3 小時
- 配置：Pico 192.168.1.64（TcpClient）↔ Pi 192.168.1.72:5000（soak_srv.py）；Pico 每秒送 1 筆，Pi 每筆回 ack、每秒 ping
- 來源：`soak_client_20261202.log`（最後一行 STAT @62400 s）、Pi `~/soak/soak_srv_20261202.log`（最後 STAT @62465 s）

## 結果（直接讀自 log）
| 項目 | Pico 端 | Pi 端 |
|:--|:--|:--|
| 連線 | 狀態變化僅 3 次（初次 connecting→awaiting_hello→up），ups=1，全程 up | accepted=1，closed=0 |
| 收發 | sent=62,397，send_fail=0，rx_bytes=532,692 | rx_reads=62,451，rx_bytes=1,237,904，pings=56,668 |
| 例外 | EXCEPTION 行 0 筆，exceptions=0 | 無 closing／error 行 |
| 迴圈最長間隔 | 14 ms（全程；第 780 s 後穩定 12–14） | — |
| 空閒記憶體 | 189,952 bytes，17 小時完全不變（無洩漏） | — |

## 判讀
- **長跑穩定性：通過**。17 小時零重連、零例外、零送出失敗、heap 不變、延遲無劣化。
- ⚠️ **hello 300 ms 假設只驗到「一次」**：全程只發生一次 connect（開機那次）且成功。重複重連時 300 ms 夠不夠、connect 失敗時的恢復行為，本輪**沒有測到**（拔線依 Jerry 指示不測）。
- 未測：拔線／Pi 重啟／server 消失後的恢復（Rev0.02 的新增行為只有 mock 測試 22 項＋開機那一次，沒有板上長跑驗證）。
- Pi 端 pings(56,668) 少於秒數(62,465)：ping 只在有 client 時計、且迴圈是 select 0.2 s 逾時推進，屬計數方式差異，不影響結論（Pico 端 rx_bytes 持續成長、無 rx timeout）。

## 結束動作
- Pico 背景 mpremote 已停（log 完整保存）；Pi `soak_srv.py` 已停（log 保留在 Pi）。
- verification 仍為 pending，待 Jerry 確認。
