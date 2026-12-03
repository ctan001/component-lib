# WIZnet-PICO-C 參考存檔（2026-12-02）
- 來源：https://github.com/WIZnet-ioNIC/WIZnet-PICO-C ，固定 commit 2f494fc57a0e950aa80749470ffe201206043cfe（main，最後 push 2026-11-13），授權 MIT（LICENSE 已存）
- 性質：**C SDK**（pico-sdk + CMake），**不是 MicroPython**。用途＝W5500 的 SPI 腳位、socket 數、初始化流程的官方參考，供寫 MicroPython host 與日後判讀問題。
- 已存：README.md、LICENSE、.gitmodules、CMakeLists.txt、examples/loopback（README＋.c）、examples/network_install/README.md、port/ioLibrary_Driver（wizchip_spi.c/.h、wizchip_gpio_irq.c/.h）、port/port_common.h、port/board_list.h
- 未存（submodule，另一 repo）：libraries/ioLibrary_Driver（https://github.com/Wiznet/ioLibrary_Driver）← W5500 驅動本體，建議下一步存；pico-sdk、mbedtls 不需要。

## 對我們有用的事實（讀自上面檔案）
1. W5500-EVB-Pico：RP2040＋W5500，SPI，**8 sockets，32 KB TX/RX buffer**（README 硬體表）。W5100S 只有 4 socket。
2. 預設 SPI 腳位（port/ioLibrary_Driver/inc/wizchip_spi.h，非 PIO 分支）：SPI0，SCK=GP18、MOSI=GP19、MISO=GP16、CS=GP17、RST=GP20、INT=GP21；`SPI_CLK 10` 且 `spi_init(SPI_PORT, SPI_CLK*1000*1000)` ＝ 10 MHz。→ **與我們 BB170／Pico-LAN-Module 腳位完全一致**。
3. 可選 USE_SPI_DMA（預設註解掉）；預設是阻塞式 spi_read/write_blocking。
4. loopback 範例：socket 0＝TCP server、1＝TCP client、2＝UDP（其餘 IPv6/DHCP），示範 socket→listen→getSn_SR 輪詢的標準流程。
5. 本 repo 是 C；MicroPython 的 WIZNET5K 底層同樣用 ioLibrary_Driver（見 project.md「W5500 + MicroPython 查證結果」）。
