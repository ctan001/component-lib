# pico-lan-module REVISIONS

| Rev | 日期 | 內容 | 狀態 |
|:--|:--|:--|:--|
| 0.01 | 2026-12-02 | 首版 driver／範例／硬體測試（備份在 drivers/micropython/_old/） | 被 0.02 取代 |
| 0.02 | 2026-12-02 | Codex 兩輪 review 後：AWAITING_HELLO 狀態、hello 必填、send 全送或失敗、socket 例外分類（errno 常數）、close／link_up 例外防護、timeout 範圍檢查、link 恢復立即重連、CS 用 finally；新增電腦端 mock 測試（22 項） | **CURRENT**；板上冒煙測試 ALL PASS；overnight 長跑 17.3 h 完成：零重連、零例外、heap 不變（摘要見 docs/soak_20261202/SUMMARY.md） |

驗證狀態：verified（2026-12-03，Jerry 確認長跑結果）；注意重複重連（hello 300 ms 假設）與拔線恢復本輪未在板上測。拔線測試依 Jerry 指示本輪不做。
