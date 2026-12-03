# WIZnet ioLibrary_Driver 參考存檔（2026-12-02）
- 來源：https://github.com/Wiznet/ioLibrary_Driver ，commit f6406a7fd2e9e527f702320929dc751ecd5b707a（＝WIZnet-PICO-C commit 2f494fc 所固定的 submodule 版本）。授權：license.txt（WIZnet，已存）。
- 這是 MicroPython `network.WIZNET5K` 底層同系列的 W5500 驅動（C）。
- 已存：README.md、license.txt、Ethernet/W5500/w5500.c／.h、Ethernet/socket.c／.h、Ethernet/wizchip_conf.c／.h。未存：Internet/（DHCP、DNS、HTTP…）、其他晶片資料夾（目前用不到）。
- 對應上層：[ref_WIZnet-PICO-C_20261202](../ref_WIZnet-PICO-C_20261202/SOURCE.md)

## 對我們有用的事實（讀自上面檔案）
1. **W5500 的 VERSIONR 寄存器位址 0x0039，值固定 0x04**（w5500.h 第 405–407 行註解與定義）。→ 與我們開機自檢「host 要讀到 W5500 VERSIONR＝0x04」一致，來源改為官方驅動而非記憶。
2. `_WIZCHIP_SOCK_NUM_` 在 wizchip_conf.h：W5500 等為 8、W5100S 為 4（第 350／352 行附近，依晶片分支）。
3. wizchip_conf.c 有 `setMR(MR_RST)` 軟體重置流程（第 642 行）。
