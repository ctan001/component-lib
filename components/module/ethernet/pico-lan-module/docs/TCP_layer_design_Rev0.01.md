# Pi ↔ Host TCP 層設計 Rev0.01（draft，2026-12-02）

**狀態：** 設計討論稿，**尚未寫程式、尚未過 Codex review**。標「⚠️假設」的是我的假設值，等 Jerry 確認或實測後才定案。
**依據（Jerry 2026-12-02 指示）：** 網段全用 192.168.1.x；**Pi（測試程式）當 TCP server、host（Pico）當 client**；Pi 斷線時 host 與 slave 維持現狀繼續跑，事件先存起來，Pi 回來補報；訊息一行一筆 JSON（見 project.md）。
**實測依據（板上，docs/bench_20261202/）：** MicroPython 用 MACRAW＋lwIP，硬體 keep-alive 不適用 → 斷線偵測靠應用層心跳＋PHY link；非阻塞 client `connect()` 1 ms、300 s 最長迴圈間隔 7 ms；link 恢復後 0.8 s 內重連；Pico 單方面關 socket 時 Pi 端舊連線會半開殘留 ~25 s。

## 1. 角色與位址
| 項目 | 設計 | 來源／備註 |
|---|---|---|
| Pi（server） | 192.168.1.72，port **5000**（⚠️假設，任選未用 port；實測用過 5000～5002） | Pi IP 為實測（ApexTester1） |
| host A／host B（client） | 靜態 IP，⚠️假設 192.168.1.64／192.168.1.80 | 實測只確認 .64 在測試當下沒人回應、.80 尚未檢查；DHCP 不用（固定位址免 DHCP 等待） |
| 一個 host 同時最多 1 條連線 | host 每次只維持 1 個 socket | 單 socket 簡化 lwIP 資源 |
| 區分 board | host 開機讀 BOARD_ID（GP22）與 strap，連線後第一則訊息自報 `board` 與 `fw` | master_unit_wiring.md |

## 2. 連線狀態機（host 端，每圈主迴圈只前進一步、**絕不阻塞**）
```
DOWN(link 斷) ──link 回來──► IDLE ──到重試時間──► CONNECTING ──連上且送出 hello──► HANDSHAKE
   ▲                                                                              │收到 Pi 的 welcome
   │ 任何錯誤／N 秒無 ack／peer closed／link 斷                                       ▼
   └──────────────── 關 socket、排程重試 ◄──────────────────────────────────────  UP
```
- **CONNECTING**：`setblocking(False)`，呼叫 `connect()` 後立刻返回（實測 1 ms）；**不要用 `poll(POLLOUT)` 判斷連上**（實測 server 不在時會誤報）。以「hello 成功送出且在 `HANDSHAKE_TIMEOUT` 內收到 welcome」才算連上。
- **UP**：每圈做非阻塞 `recv`（讀 Pi 命令／ack）、到時間就送 status／heartbeat；`send` 回 `EAGAIN`（link 斷或緩衝滿）就視為錯誤。
- **斷線判定（任一成立）：** ①PHY link＝False（`nic.isconnected()`）；②`send`／`recv` 出現錯誤或 peer closed；③**`RX_TIMEOUT` 內沒收到 Pi 的任何訊息**。
- **重試退避：** 失敗後等 `RETRY_MIN` 再試，連續失敗逐步加到 `RETRY_MAX`（避免 Pi 當機時一直打），成功後歸零。
- **每圈時間預算：** TCP 服務函式每圈最多做固定工作量（⚠️假設 ≤ 5 ms；實測最長圈 7 ms），超過就下一圈再做，確保安全迴圈（100 ms）與 WDT 餵狗不受影響。

| 參數 | 初值 | 依據 |
|---|---|---|
| `HEARTBEAT_INTERVAL`（host→Pi status 兼心跳） | 1 s | 已定：host 每秒彙整一次（project.md） |
| `RX_TIMEOUT`（沒收到 Pi 任何訊息就斷） | 5 s | ⚠️假設；板上測試用 5 s 成功（link 斷後 4.4 s 判定） |
| Pi 端對 host 的 `RX_TIMEOUT` | 5 s | ⚠️假設；實測 Pi 6.6 s 偵測 |
| `HANDSHAKE_TIMEOUT` | 2 s | ⚠️假設 |
| `RETRY_MIN`／`RETRY_MAX` | 1 s／10 s | ⚠️假設（實測 1.3 s 重試週期可行） |
| 重連後恢復時間 | 實測 0.8 s（link 回來到 UP） | 實測 |

## 3. Pi server 端規則（Python）
1. 用 `selectors`／`asyncio` 同時服務兩個 host（board A、B）。
2. **同一 `board` 重新 hello → 關掉並取代舊連線**（實測 Pico 在 link 斷時關 socket，Pi 這端會留半開連線 ~25 s）。
3. 對每個 client 也設應用層 `RX_TIMEOUT`；另可開 Pi 這邊的 TCP keepalive 當第二道保險（Linux 有 `TCP_KEEPIDLE` 等）。
4. 收到 hello 回 `welcome`（含 Pi 目前時間、是否要補報 `since_eseq`）。
5. **Pi 不是安全機制**：Pi 斷線／重開機都不影響 host 與 slave 的保護動作。

## 4. 訊息格式（JSON，一行一筆，`\n` 結尾；UTF-8）
共通欄位：`t`（類型）、`seq`（該方向遞增序號）、`ts`（host 開機毫秒，host→Pi 才有）。

**host → Pi**
| `t` | 內容 | 頻率／可靠性 |
|---|---|---|
| `hello` | `board`、`fw`（host 韌體版本）、`strap`、`eseq_last`（host 已產生的最大事件序號）| 連上後第一則 |
| `status` | `run`（host 狀態機：IDLE／SELF_CHECK／ARMED／SEQUENCING／RUNNING／LOCKED）、`slaves`（15 筆，每筆 `id`、`st`、`tc`、`duty`、`sp`、`f`、`w`；欄位對應 slave 18 byte frame）| 每秒一則；**不補報**（只有最新值有意義）|
| `event` | `eseq`（事件序號）、`id`、`code`、`val`（過溫切斷、TC 故障、slave 失聯、E-stop、命令被拒…）| 發生就送；**可靠**：Pi 回 `ack` 前保留，重連後補報 |
| `reply` | 對 Pi 命令的回覆：`req`（命令序號）、`ok`、`reason`（被拒原因）| 每個命令一則 |

**Pi → host**
| `t` | 內容 |
|---|---|
| `welcome` | 回應 hello：`since_eseq`（Pi 已收到的最大事件序號，host 從其後補報）|
| `ack` | `eseq`：Pi 已收到事件到此序號，host 可釋放緩衝 |
| `cmd` | `req`（命令序號）、`op`（`set_setpoint`、`start`、`stop`、`clear_fault`、`arm`…）、參數 |
| `ping` | 無命令時每秒送一則（讓 host 的 `RX_TIMEOUT` 有東西可判）|

**大小估算（Python 計算，緊湊 JSON）：** 15 筆 slave 的 `status` ≈ **1.1 KB／則**，每秒一則 ≈ 3.9 MB／小時（1000 h ≈ 3.9 GB）；`event` 一則約 81 byte。→ 頻寬遠小於 100 Mbps；**Pi 端存檔量要自己決定**（例如只存變化或降頻），這不是 host 的問題。

## 5. Pi 斷線期間（host 自治）
- host、slave 狀態機照常運行；**所有保護動作與 Global Rules 不依賴 Pi**。
- `event` 存進 host RAM 環形緩衝；**緩衝容量待定**（⚠️每筆 ~81 byte，100 筆 ≈ 8 KB；host RAM 餘量要實測 `gc.mem_free()` 後決定），滿了丟最舊的並記一個「`events_dropped`」計數，重連後在 hello 報給 Pi。
- `status` 不緩衝（Pi 回來只看最新）。
- **權威狀態在 host**：E-stop 鎖定、Pi re-arm 需求等狀態保存在 host；Pi 重連後以 hello／status 讀回，**不能因為 Pi 重連就自動解除鎖定**。
- Pi 斷線期間來不及的 `cmd` 不排隊（命令只在連線中有效），避免 Pi 回來後執行過期命令。

## 6. 與其他設計的關係
- **E-stop／24V 掉電流程**（project.md）：由 host 的硬體腳位偵測與 I2C 廣播 STOP 完成，**完全不經 TCP**；TCP 只負責「通報」與「Pi re-arm 命令」。
- **setpoint 規則**：`set_setpoint` 僅在 run 開始前接受，執行中收到回 `reply ok=false reason="run_started"`，並產生 `event`（Jerry 規則：命令被拒要回報）。
- **Pi 設定溫度的提示**（project.md）屬 Pi 程式的 UI，不在 TCP 層。

## 7. 待 Jerry 決定／待實測
1. host 的 IP（⚠️.64／.80）與 server port（⚠️5000）。
2. 各逾時參數（`RX_TIMEOUT`＝5 s 等）。
3. 事件緩衝容量（需先量 host RAM）。
4. 是否需要認證／加密：目前假設封閉內網，**不做**（若需要請 Jerry 說明）。
5. 長時間（數小時）穩定度尚未測；lwIP 長跑是否有記憶體洩漏要實測。
6. 實作語言（MicroPython 或 C）仍待討論；本設計以 MicroPython 實測為基礎。
7. 開工前流程：本設計定案 → 寫 host TCP 層程式 → **先過 Codex review** → 才上板（CODEX-REVIEW 規則）。
