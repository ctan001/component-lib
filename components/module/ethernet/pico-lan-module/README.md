# pico-lan-module — Pico LAN Module（RP2040 + W5500）

**類別**：module/ethernet　**介面**：SPI（W5500）＋ RJ45　**邏輯**：protocol
**狀態**：✅ verified（Rev0.02，2026-12-03；未板測：重複重連、拔線恢復）

## 用在什麼地方
以後任何專案要用這個 Module 的乙太網路，直接從這裡拿：`drivers/micropython/pico_lan.py`（driver）、`firmware/`（要燒的韌體）、`docs/`（控制機制與設計）。首次使用案：msa312-htol-thermal-control（host 與 Pi 之間的 TCP）。

## 快速開始（4 步）
1. **燒韌體：**板子按住 BOOTSEL 接 USB，把 `firmware/W5500_EVB_PICO-20260824-v1.29.0.uf2` 拖進 `RPI-RP2` 磁碟。**不能用通用 RPI_PICO 韌體（沒有 Ethernet）。**
2. 接網路線到 switch。
3. 把 `drivers/micropython/pico_lan.py` 複製進你的專案；改 `drivers/micropython/example.py` 的 IP 與 port。
4. 驗證（在本元件資料夾內執行）：`mpremote connect <COMx> mount drivers/micropython run pico-test/test_pico_lan.py`；預期 `RESULT: ALL PASS`。

## 接腳（來源：WIZnet-PICO-C `wizchip_spi.h`、KiCad 專案）
| 接腳 | 功能 |
|:--|:--|
| GP18 / GP19 / GP16 | SPI0 SCK / MOSI / MISO |
| GP17 | W5500 CS |
| GP20 | W5500 RST（低電平至少 0.5 ms，datasheet p60） |
| GP21 | W5500 INT（MicroPython 驅動不用） |

## Driver API（`pico_lan.py`）
| 名稱 | 用途 |
|:--|:--|
| `PicoLan()` | 硬體重置、用 SPI 讀 VERSIONR 確認是 W5500（0x04，否則丟 `PicoLanError`）、啟動介面 |
| `set_static_ip(ip, netmask, gateway, dns)` | 設定靜態 IP |
| `link_up()` / `wait_link(timeout_ms)` | 網路線／連線狀態；`wait_link` 只用在開機階段（會阻塞） |
| `TcpClient(lan, host, port, hello, rx_timeout_ms, retry_ms)` | 非阻塞 TCP client；`hello` 必填；每圈呼叫一次 `service()`，用 `send()`／`receive()` 收發原始 bytes（不分行）；狀態 `down／idle／connecting／awaiting_hello／up`，**對端送出第一筆資料才算 up，up 才能 `send()`**；`send()` 全送或失敗（部分寫入＝關閉連線，呼叫端要重送整則）；`rx_timeout_ms` 只是「有 byte 到達」的看門狗，協議層要自己驗心跳 |

## ⚠️ 已實測的陷阱（都有紀錄在 docs/）
1. **MicroPython 把 W5500 當 MACRAW 收發器，TCP/IP 在 RP2040 的 lwIP 跑**（SPI 直讀：socket 0 的 `Sn_MR=0x84`、`Sn_SR=0x42`，socket 1–7 CLOSED）。W5500 的硬體 keep-alive、RTR／RCR、8 個硬體 socket **都不適用**。
2. **斷線偵測要靠應用層心跳**：`TcpClient` 用 `rx_timeout_ms`（預設 5 s）內沒收到任何資料就判死；所以對端必須定期回資料。拔線實測：link 旗標即時 False、5 s 逾時判死、插回 0.8 s 內重連。
3. **建構 `WIZNET5K` 後必須 `nic.active(True)`**，否則沒有啟動。
4. **`isconnected()` 在設定 IP 之前一直是 False**（即使網線已插）→ 先 `set_static_ip()` 再看 link。
5. **不要用 `poll(POLLOUT)` 判斷連上**：server 不在時它也回「可寫」。`TcpClient` 以「對端有送資料」才算 UP。
6. 啟動時主控台可能印一次 `wiznet5k_send_ethernet: fatal error -5`，連線正常後無影響（實測每次開機都會出現）。
7. `connect()` 是非阻塞的（實測 1 ms）；本 driver 整個迴圈最長間隔實測 6–7 ms（含斷線重連）。
9. **已知限制（⚠️ 假設）**：connect 後固定等 `hello_delay_ms`（300 ms，v1.29.0 實測夠用）就送 hello，沒有檢查 connect 完成；若 connect 其實失敗，最多多等 `rx_timeout_ms` 才重連。Codex 兩輪都點到，以 overnight 測試實證。
8. Pico 在 link 斷開時自己關 socket，**對端（Pi）會殘留半開連線約 25 s**，server 要在同一 client 重連時關掉舊連線。

## 內容
| 路徑 | 說明 |
|:--|:--|
| `drivers/micropython/pico_lan.py`、`example.py` | driver 與範例 |
| `pico-test/test_pico_lan.py` | 硬體測試（板上，需接 Pi 的 192.168.1.72；測試用 port 5999 無人監聽） |
| `pico-test/test_tcp_client_mock.py` | 電腦端 mock 測試（`py -3 pico-test/test_tcp_client_mock.py`，22 項，不用板子） |
| `docs/soak_20261202/` | overnight 長跑：Pi 端 `soak_srv.py`、Pico 端 `soak_client.py`、兩邊 log |
| `drivers/micropython/_old/` | Rev0.01（Codex review 前）備份 |
| 審查紀錄 | msa312 專案 `review/codex_pico_lan_driver_*20261202.md`（兩輪） |
| `firmware/` | 官方 MicroPython `W5500_EVB_PICO` v1.29.0 .uf2（1.1 MB）與來源 |
| `datasheet/W5500_ds_v110e.pdf` | W5500 datasheet v1.1.0 |
| `reference/ref_WIZnet-PICO-C_*`、`ref_ioLibrary_Driver_*` | 官方 C SDK／驅動原始碼（學控制機制用，golden sample），各有 SOURCE.md |
| `docs/W5500_control_mechanism_study_Rev0.01.md` | W5500 控制機制學習筆記（含 MicroPython 勘誤） |
| `docs/TCP_layer_design_Rev0.01.md` | Pi ↔ host TCP 層設計（draft） |
| `docs/bench_20261202/` | 板上實測腳本與紀錄（server／client／拔線） |

## 驗證狀態
✅ verified（2026-12-03，Jerry 確認）— 硬體測試 ALL PASS、Codex 兩輪 review、mock 22 項、overnight 17.3 h 零重連零例外（docs/soak_20261202/SUMMARY.md）。⚠️ 未板測：重複重連（hello 300 ms 假設只驗開機一次）、拔線恢復（Rev0.02 前的舊版拔線實測見 docs/bench_20261202）。
