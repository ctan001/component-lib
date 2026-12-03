# W5500 控制機制學習筆記 Rev0.01（draft，2026-12-02）

**目的（Jerry 2026-12-02）：** 把 WIZnet 官方 C driver 當 golden sample，學「可預測的控制機制」（怎麼控制 LAN module、怎麼做 TCP/IP），再跟 datasheet 逐項比對，之後用 datasheet 全功能去擴充。C 或 Python 實作之後再討論。
**範圍：** 只讀文件與原始碼，沒有上板測試；所有「實測待確認」的項目都標明。

**來源（都在 docs/ 內）**
- D＝W5500 datasheet v1.1.0（`ref_W5500_datasheet_20261202/W5500_ds_v110e.pdf`，頁碼為該 PDF）
- L＝ioLibrary_Driver commit f6406a7（`ref_ioLibrary_Driver_20261202/`）
- P＝WIZnet-PICO-C commit 2f494fc（`ref_WIZnet-PICO-C_20261202/`）

## ⚠️ 勘誤（2026-12-02 板上實測，Rev0.01 內）
下列內容描述的是 **W5500 硬體 TCP 模式（官方 C driver 的用法）**。**MicroPython 的 `network.WIZNET5K` 不是用這個模式**：實測 socket 0 的 `Sn_MR=0x84`、`Sn_SR=0x42（SOCK_MACRAW）`，socket 1–7 為 CLOSED（SPI 直讀暫存器）→ W5500 在 MicroPython 裡只當「乙太網路收發器（MACRAW）」，**TCP/IP 在 RP2040 上由 lwIP 軟體處理**。因此 §5 的 RTR／RCR 重送逾時（31.8 s）、§6 的 `Sn_KPALVTR` 硬體 keep-alive、§4 的 socket 狀態機與 8 個 socket 的說明，**對 MicroPython 都不適用**；MicroPython 的 `socket` 只露出 `SO_REUSEADDR`、`SO_BROADCAST`、`TCP_NODELAY`，沒有 `TCP_KEEPIDLE` 等。§2（SPI frame）、§3（硬體重置、VERSIONR、PHY link）仍適用（VERSIONR 讀到 0x04、PHYCFGR 讀到 LNK／100M／全雙工）。**結論：斷線偵測改用應用層（心跳／ack 逾時）＋PHY link 旗標**，見 project.md 與記憶 project_msa312_pi_server。若日後改用 C 的硬體 TCP 模式，本筆記原內容才適用。

## 1. 控制模型總覽（一句話）
主機只做三件事：**①用 SPI 讀寫暫存器 ②把資料寫進／讀出 socket 的 TX／RX 緩衝 ③用 Sn_CR 下命令，再看 Sn_SR／Sn_IR 判斷結果。** TCP/IP 協定本身（ARP、握手、重送、ACK）全在晶片內。

## 2. 第 1 層：SPI frame（D p13–19；L w5500.c）
| 項目 | datasheet | driver 實作 | 一致？ |
|---|---|---|---|
| frame 結構 | 16 bit 位址＋8 bit 控制＋N byte 資料（D p14） | `WIZCHIP_READ/WRITE`：先送 AddrSel 的 3 byte（位址高、低、控制），再收／送資料 | ✔ |
| 控制 byte | BSB[7:3]、RWB[2]（0 讀 1 寫）、OM[1:0] | `AddrSel \|= (_W5500_SPI_READ_ or _WRITE_) \| VDM(0x00)`；READ＝0x00<<2、WRITE＝0x01<<2 | ✔ |
| 資料長度模式 | VDM（CS 決定長度，OM＝00）或 FDM（OM＝01/10/11＝1/2/4 byte）（D p16–17） | **只用 VDM**，每次存取一個 CS 低區間 | ✔（FDM 未用，可當擴充） |
| CS | 每個 frame 一次 CS 下降…上升（D p13） | 每次 READ/WRITE 都 `CS._select()`…`_deselect()` | ✔ |
| 循序存取 | CS 保持低時位址自動 +1（D p14） | `READ_BUF/WRITE_BUF` 用一個 frame 連續讀寫 | ✔ |
| SPI mode | Mode 0 與 3（D p12–13） | pico-sdk `spi_init` 預設（P 的 wizchip_spi.c 未另設格式）；mode 在 P 中沒有明確設定，**我沒有查證 pico-sdk 預設值，待確認** | ？ |
| 時脈 | 理論 80 MHz，**保證 33.3 MHz**（D p61） | P 設 10 MHz | 保守 ✔ |

**區塊選擇（BSB）：** 共同暫存器＝00000；socket n 暫存器＝`(4n+1)`、TX 緩衝＝`(4n+2)`、RX 緩衝＝`(4n+3)`，其餘為保留，**選到保留區會造成誤動作**（D p15–16）。→ 我們實作時對 socket 號與區塊要做範圍檢查。
**耗時估算（我用 Python 算，SPI 10 MHz／33.3 MHz）：** 單 byte 暫存器存取（24 bit 表頭＋8 bit）＝3.2 µs／0.96 µs；讀一次 16 bit 的 FSR 要連讀兩遍確認＝至少 4 個 frame＝12.8 µs／3.84 µs；寫 100 byte 資料＝82.4 µs／24.7 µs。→ **單次 SPI 操作遠小於我們 host 的 100 ms 安全迴圈**，瓶頸不在 SPI，而在 driver 的阻塞等待（見 §7）。

## 3. 第 2 層：啟動／重置序列
**硬體重置（D p60）：** RSTn 低電平至少 **500 µs**（TRC）；放開後 PLL 鎖定最多 **1 ms**（TPL）。P 的 `wizchip_reset()` 做法：RST 拉低 100 ms、放開再等 100 ms（遠大於下限，保守）。
**軟體重置（L wizchip_conf.c `wizchip_sw_reset`）：** 先**讀出** MAC／GW／SUBNET／IP → 寫 `MR_RST` → 空讀 MR 當延遲 → **再寫回**四組網路參數。→ 因為重置會清掉暫存器，這個「存起來再寫回」是 driver 的設計重點。
**緩衝配置（D p52–53；L `wizchip_init`）：** 每個 socket 的 TX／RX 各可設 0／1／2／4／8／16 KB，**TX 總和 ≤16 KB、RX 總和 ≤16 KB**（超過會收發錯誤）；預設每 socket 2 KB。P 的初始化設 8 個 socket 全部 2 KB。→ README 寫的「32 KB」＝TX 16＋RX 16，不是一個 32 KB 池。
**PHY link：** 讀 PHYCFGR 的 LNK 位元（D p42；L `wizphy_getphylink`）。P 在 `wizchip_initialize` 裡用 `do{…}while(link==OFF)` **無限等待**（無逾時）。
**版本確認：** VERSIONR 0x0039 ＝ 0x04（D p43；L w5500.h 註解）。✔ 與 driver 一致。
**網路參數：** SHAR（MAC）、GAR、SUBR、SIPR（`wizchip_setnetinfo` 一次寫）。**`socket()` 開 TCP 前會檢查 SIPR 是否為 0，為 0 就回錯誤 `SOCKERR_SOCKINIT`**（L socket.c）→ 開 socket 前必須先設好 IP。

## 4. 第 3 層：socket 命令與狀態機（D p46–50；L socket.c）
**命令（寫 Sn_CR，晶片接受後自動清零，但命令仍在執行，要看 Sn_IR／Sn_SR 才知道完成，D p46）：** OPEN 0x01、LISTEN 0x02、CONNECT 0x04、DISCON 0x08、CLOSE 0x10、SEND 0x20、SEND_MAC 0x21、SEND_KEEP 0x22、RECV 0x40。
**狀態（Sn_SR）：** CLOSED 0x00 → INIT 0x13（TCP OPEN 後）→ LISTEN 0x14 → ESTABLISHED 0x17；對方先關閉＝CLOSE_WAIT 0x1C；暫態 SYNSENT 0x15／SYNRECV 0x16／FIN_WAIT 0x18／CLOSING 0x1A／TIME_WAIT 0x1B／LAST_ACK 0x1D。**收到 RST 一律直接變 CLOSED（D p47）。**
**TCP server 標準流程（L loopback.c `loopback_tcps`，對照 D p46）：**
| 目前 Sn_SR | driver 動作 |
|---|---|
| CLOSED | `socket(sn, TCP, port, flag)`：先 `close`、寫 Sn_MR、寫 Sn_PORT、OPEN、**忙等到 Sn_SR≠CLOSED** |
| INIT | `listen(sn)`：寫 LISTEN、等 Sn_CR 清零、確認 Sn_SR＝LISTEN，否則 `close` |
| ESTABLISHED | 若 Sn_IR 有 CON 位元就寫 1 清除；若 Sn_RX_RSR>0 就 `recv` 再處理 |
| CLOSE_WAIT | `disconnect(sn)`（DISCON，回到 CLOSED）→ 下一圈重新 socket／listen |
**資料收發（D p53–56；L `wiz_send_data`／`wiz_recv_data`）：**
- 送：①讀 Sn_TX_FSR 確認空間夠（**16 bit 暫存器要連讀兩次到值相同**，D p54；L `getSn_TX_FSR` 照做）②讀 Sn_TX_WR 當寫入起點③寫資料進 TX 緩衝④Sn_TX_WR += len⑤下 SEND。
- 收：①讀 Sn_RX_RSR 看有多少②讀 Sn_RX_RD 當讀取起點③讀資料④Sn_RX_RD += len⑤**下 RECV 通知晶片指標已更新**。
- 指標都是 16 bit 環繞（進位忽略，D p55）。
- 送完後 driver 用 Sn_IR 的 SEND_OK 位元（D p48）判斷上一包是否送完；下一次 `send` 前若還沒送完，非阻塞模式回 `SOCK_BUSY`。
**Sn_IR 位元（D p48，寫 1 清除）：** CON(0)、DISCON(1)、RECV(2)、TIMEOUT(3)、SEND_OK(4)。連線失敗＝TIMEOUT 並回 CLOSED。

## 5. 重送與逾時（D p38 RTR/RCR）
- RTR 單位 100 µs，預設 0x07D0＝2000＝200 ms；RCR 預設 8。
- datasheet 範例算出 ARP 逾時＝RTR×(RCR+1)＝1.8 s，TCP 逾時＝31.8 s（D 範例，RTR＝2000、RCR＝8；我用同式驗算與範例一致）。→ **預設下，對端消失後最久要約 31.8 s 才會讓 socket 變 CLOSED。** 可用 `wizchip_settimeout` 調（L）。

## 6. 比對結果：datasheet 有、driver 範例沒用的功能（擴充候選）
| 功能 | datasheet 出處 | 對我們的價值 |
|---|---|---|
| **TCP keep-alive（Sn_KPALVTR，單位 5 s；0＝關閉；SEND_KEEP 手動）** | D p57（Sn_KPALVTR）、p47（SEND_KEEP 命令）| **關鍵。** 拔網路線時不會收到 FIN／RST，socket 會一直停在 ESTABLISHED；沒有 keep-alive 就偵測不到 Pi 斷線。driver 有 `SO_KEEPALIVEAUTO`（L socket.c）可設。要偵測 15 s 內斷線→KPALVTR＝3。**注意：datasheet 說 KA 只在「ESTABLISHED 且至少收發過一次資料之後」才會送（D 同頁）。** |
| 硬體中斷腳 INTn：IR/IMR、SIR/SIMR、Sn_IMR、INTLEVEL（D p34–37） | 我們 BB170 有接 INT＝GP21 | 可讓 host 不必輪詢；但不是必要，輪詢 Sn_SR／Sn_RX_RSR 即可。 |
| PHYCFGR 手動設定速率／雙工、PHY 重置、掉電模式（D p42–43） | | 強制 100M 全雙工、偵測 link 變化（LNK、SPD、DPX 位元）。 |
| Sn_MR 的 ND（No Delayed ACK）（D p44–45） | | 預設 ACK 會延遲 RTR 時間；開 ND 降低 1 Hz JSON 的延遲。driver 有 `SF_TCP_NODELAY`。 |
| FDM（固定 1/2/4 byte 資料長度，OM≠00，D p16–17） | | 省 CS 切換；對我們收益小。 |
| 每 socket 緩衝可調（D p52） | | 我們只需 1 個 TCP socket，可把緩衝集中給它（例如 16 KB）；目前 2 KB 已遠夠 1 Hz JSON。 |
| IR 的 UNREACH、CONFLICT（IP 衝突）、UIPR/UPORTR（D p35、p41） | | 偵測 IP 衝突（兩片 host 的 IP 設錯時）。 |
| Sn_TTL、Sn_TOS、Sn_MSSR、Sn_FRAG（D p52） | | 一般用不到。 |
| Wake-on-LAN、PPPoE、MACRAW、UDP multicast | | 與本案無關。 |

## 7. 對 driver 的警告：不適合直接搬進 host 安全迴圈的地方（來自 L／P 原始碼，已讀行號）
1. `socket()` 結尾 `while(getSn_SR(sn)==SOCK_CLOSED);` — 無逾時忙等。
2. `listen()` 內 `while(getSn_CR(sn));` — 等命令清零，無逾時。
3. `disconnect()` 在**阻塞模式**下 `while(getSn_SR(sn)!=SOCK_CLOSED)` 等到逾時（最久約 31.8 s）；非阻塞模式（flag 含 `SF_IO_NONBLOCK`）會立刻回 `SOCK_BUSY`。
4. `send()`／`recv()` 在阻塞模式會一直等；**要用 `SF_IO_NONBLOCK` 旗標開 socket**才會回 `SOCK_BUSY` 而不卡住。
5. P 的 `wizchip_initialize` 的 PHY link 迴圈**無限等待**，拔線開機會永遠卡住。
6. `loopback_tcps` 一次只服務一個連線，連線結束後要走 CLOSE_WAIT→disconnect→socket→listen 重新來過；Pi 重連時，這段時間內的連線請求會被拒。
→ **若 host 要同時餵 WDT、跑安全迴圈，所有等待都要加逾時或改成狀態機（每圈只前進一步）。** 這是我們實作時相對於 golden sample 的主要偏離點，需記錄為設計決定。

## 8. 還不確定／待實測（不猜）
1. MicroPython `WIZNET5K` 是否暴露 keep-alive、非阻塞、逾時、中斷等功能：**我沒有查到**，要看 MicroPython 的 `network_wiznet5k.c`／`modnwwiznet5k`（下一步建議下載存檔後讀）。
2. SPI mode：P 的程式沒顯式設定；pico-sdk 預設值我沒查證。
3. 拔線後實際多久 socket 才變 CLOSED、keep-alive 實際行為：要上板。
4. 單 socket server 在 Pi 重連時的空窗長度：要上板。

## 9. 建議下一步（待 Jerry 決定）
- A. 下載 MicroPython 的 WIZNET5K 實作原始碼存檔，對照本筆記看它包了哪些、少了哪些功能。
- B. 用本筆記的「控制機制」寫出我們 host 的 TCP 層設計（狀態機、逾時、keep-alive、重連），過 Codex review。
- C. 上板實測（需 Jerry 說「開始執行」＋接線）。
- D. C 或 MicroPython 的選擇，待 A 的結果再討論。
