# G7615AV5 BootWeb 源码改造说明

本目录以 `czghzh/BootWeb`（原生支持 ZX279133 / G7615AV5、185 MiB 统一 UBI、mtd6 安装位、免拆回原厂）为底座，
融合 `traceless/zte133-flash` 的 bootweb 按键门与状态机设计，针对**当前 Mode3 16M kernel + 217M UBI 布局**做定向改造。

## 上游来源

| 组件 | 来源 | 用途 |
|---|---|---|
| 裸机 BootWeb 主体（SPI-NAND / 网口 / HTTP / 185M UBI / 分区还原） | `github.com/czghzh/BootWeb` | G7615AV5 原生底座，`bootweb-133.uImage` 加载地址 `0x8f000000`，驻留 `mtd6 middle @0x1100000` |
| 按键门 `entry_gate.c`（参考副本在 `reference/entry_gate.c`） | `github.com/traceless/zte133-flash` | 连续按住 3 秒 + GPIO 校验 fail-closed + LED 反馈 |
| F7005 对齐文档（参考副本在 `reference/`） | `github.com/traceless/zte133-flash` | 包格式 / env 顺序 / 写入顺序 / 安全护栏对照 |

## 本次改动清单

1. **`bootweb/entry_wps.c`（新增）**
   - 移植 `traceless/zte133-flash/bootweb/src/entry_gate.c` 的 `bw_entry_io` 门控语义：
     - `gpio_verified()`：先连续两次采样确认按键 GPIO 可读且稳定，否则返回 -1（fail-closed，禁用按键入口，避免误进恢复台）；
     - `pressed()`：低电平有效，WPS 优先（GPIO 47 / gpio2.15），其次 WLAN（48）、Reset（25）；G7611V2 为 WPS 0 / WLAN 30 / Reset 25；
     - `poll()`：10 ms 轮询，`led()`：FAULT/LOS 红灯按 250 ms 节拍闪烁提示；
     - `hold_ms`：必须**连续按住 3000 ms** 才进入恢复台，中途松开即正常启动。
   - 相比旧版 `main.c` 的 50 ms 去抖（易误触），以及上游 vhu231 已发布 `bootweb-g7615av5.uImage` 中"按键检测为空函数"的问题，本文件是实打实的 WPS 按键入口实现。

2. **`bootweb/main.c`**
   - 移除 50 ms 去抖循环，改为调用 `bw_wps_hold_entry(BOOTWEB_WPS_HOLD_MS)`；
   - 启动日志明确打印 `Hold WPS (GPIO 47) for 3000 ms to enter Web recovery...`；
   - GPIO 校验失败只禁用按键入口并继续正常引导（不会因按键电路差异导致 ZWRT 无法启动）。

3. **`bootweb/hw.h`**
   - 为 G7615AV5 显式定义 `GPIO_BTN_WPS 47U`（与 `GPIO_BTN_LED` 同脚，gpio2.15，低电平有效），并为 ZX279132 / F7610U 补齐同名别名；
   - 新增 `BOOTWEB_WPS_HOLD_MS 3000U`；
   - 声明 `int bw_wps_hold_entry(uint32_t hold_ms)`；
   - `BOOTWEB_VERSION` 升为 `"v2.1-wps"`，便于在串口/网页辨认是否为改造版。

4. **`bootweb/Makefile`**
   - `SRCS_C` 加入 `entry_wps.c`，使 `bootweb-133.uImage` 等三个变体均链接按键门。

5. **`bootweb/ctl/zx_bootweb_ctl.c`**
   - `detect_device_mtd()` 增加 Mode3 217M 布局识别：当 `/proc/mtd` 同时出现 `kernel=16MiB @0x1700000` 与 `ubi=217MiB @0x2700000` 时，明确报 `MODE3_217M layout detected` 并提示先执行 `run.sh stage1..stage3` 用 11 分区备份恢复原厂，再安装 BootWeb；避免给出含糊的 "middle not found" 错误或误装。

## 保持不变的关键约束（G7615AV5 / ZX279133）

- 物理块写保护白名单（`hw.c:is_writable_block`）：
  - `0..19` 永久只读（BootROM + RSA 签名 U-Boot）
  - `20..23` 可写（U-Boot env @0x280000，128 KiB）
  - `136..183` 可写（mtd6 middle 6 MiB，BootWeb 与 zxbw_state）
  - `184..567` 永久只读（原厂 kernel1 48 MiB @0x1700000，免拆回原厂的底牌）
  - `568..2047` 可写（185 MiB 统一 UBI @0x4700000）
- U-Boot env 引导链：`bootcmd=mw.l 0x8c000000 0; nand read 0x8e000000 0x1100000 0x40000; bootm 0x8e000000; setenv bootargs; bootm 0x8c000000; run bootcmd_orig`，`.flags=bootcmd:sr` 在前。
- 分区还原与卸载：`bootweb_boot_oem_once()` / `bootweb_restore_oem_boot()` 均先校验 kernel1 OEM magic + CRC32，再恢复 env、清空 mtd6；Web UI 支持上传 mtd8~mtd11 备份还原后端分区。

## 云端编译（2026-12-24 已完成）

源码与构建流水线已推送到 `https://github.com/liayme/zte133-flash`：

- `g7615av5/bootweb-src/` —— 本目录源码（含 WPS 按键门与 Mode3 识别）
- `g7615av5/tools/mtd_flash.c` —— AArch64 MTD 读写助手
- `.github/workflows/build-g7615av5-bootweb.yml` —— `ubuntu-24.04` + `gcc-aarch64-linux-gnu` 13.3 云端交叉编译
- `g7615av5/dist/` —— 自动回传的编译产物与 `SHA256SUMS.txt`

GCC 13 裸机适配额外修复（已同步回本目录）：
1. `bootweb/Makefile`：`CFLAGS` 增加 `-fno-tree-loop-distribute-patterns`，新增 `bootweb-g7615av5.uImage` 目标（镜像名 **`ZX133 BootWeb`**，与 `hw.h:BOOTWEB_IH_NAME`、`zx_bootweb_ctl.c:cfg->ih_name` 及 `flash_g7615av5.py` 完全一致）；
2. `bootweb/hw.c`：新增 freestanding `memcpy` / `memset`（volatile 字节循环），解决 GCC 13 在 `sha1_sum` 中合成 `memcpy` 调用导致的 `-nostdlib` 链接报错；
3. 云端安装 `libc6-dev-arm64-cross` 以静态编译 `ctl/zx_bootweb_ctl`。

流水线产物卫检（2026-12-24 11:44 干净重建后生效）：
- `actions/checkout@v4` 固定 `ref: main`，提交产物后 `git push origin main`；
- 每次打包先 `rm -f g7615av5/dist/*`，不保留旧产物；
- 校验 uImage magic / 长度 / load=entry=`0x8f000000` / 镜像名 `ZX133 BootWeb` / 64 字节头 CRC32 / payload CRC32，
  并确认 payload 含 `v2.1-wps` 与 `Hold WPS`；校验 4 个工具均为 ELF64 LE AArch64；
- 校验通过后才生成 `SHA256SUMS.txt` 并提交回 `g7615av5/dist/`；Actions artifact 保留期缩短为 7 天。

重新编译：GitHub Actions → **Build G7615AV5 BootWeb & Tools** → Run workflow（勾选 `commit_artifacts` 自动回传，可选 `publish_release`），
或推送改动至 `g7615av5/bootweb-src/` / `g7615av5/tools/` / workflow 自动触发。
2026-12-24 11:44 额外修复：此前 `bootweb-g7615av5.uImage` 头标识误写为 `G7615AV5 BootWeb`，与
`zx_bootweb_ctl.c`（`cfg->ih_name = "ZX133 BootWeb"`）及 `hw.h:BOOTWEB_IH_NAME` 不一致，会导致
`zx_bootweb_ctl install` 与网页原地升级拒绝镜像。已修正 Makefile + workflow 严格校验 + `flash_g7615av5.py`，
清空旧产物后重新云端编译（run `51502870145`），最终 `bootweb-g7615av5.uImage` SHA256 =
`78c0f06cf1c00f0e35e79050e7463af7017e10a9ca5854c293d4dd2bda680a40`；其余 5 个工具哈希不变。
最终产物已覆盖本套件 `tools/`，`config.sh` 中的 `BOOTWEB_UIMAGE_SHA` / `MTOOL_SHA` / `ZXCTL_SHA` / `ZXRECV_B64_SHA` 与之对应，可直接执行 `bash run.sh preflight` 核验。
