# G7615AV5 (ZX279133) BootWeb 云端编译

本目录与 `traceless/zte133-flash` 上游的 F7005 BootWeb 完全独立，专用于 **ZTE ZXHN G7615AV5 / ZX279133**：

- 底座：`czghzh/BootWeb`（185 MiB 统一 UBI、mtd6 安装位、原厂 kernel1 永久写保护、免拆回原厂）
- 改造：融合 `traceless/zte133-flash/bootweb/src/entry_gate.c` 的 fail-closed GPIO 校验 + **连续按住 WPS 3 秒**进入 BootWeb（G7615AV5 WPS = GPIO 47 / gpio2.15，低电平有效）
- 详见 [CHANGES.md](CHANGES.md)

## 目录

| 路径 | 说明 |
|---|---|
| `bootweb-src/` | AArch64 裸机 BootWeb 与设备端 `zx_bootweb_ctl` 源码 |
| `tools/mtd_flash.c` | initramfs 下 AArch64 Linux MTD 读写工具源码 |
| `dist/` | GitHub Actions 自动编译产物（含 `SHA256SUMS.txt`） |
| `../.github/workflows/build-g7615av5-bootweb.yml` | 云端交叉编译流水线 |

## 触发云端编译

在 GitHub 仓库 **Actions → Build G7615AV5 BootWeb & Tools → Run workflow** 手动触发，
或推送改动到 `g7615av5/bootweb-src/`、`g7615av5/tools/` 自动触发。

`ubuntu-24.04` + `gcc-aarch64-linux-gnu` 编译，产物：

- `bootweb-g7615av5.uImage` — Legacy uImage，加载/入口 `0x8f000000`，镜像名 `G7615AV5 BootWeb`，可直接替换刷机工具中的同名文件，也可在 BootWeb 网页「更新 BootWeb」原地升级
- `zx_bootweb_ctl` — 设备端管理工具（AArch64 静态）
- `zx_bootweb_ctl_ponwrt` — OpenWrt 精简版（`-DPONWRT_FIRMWARE`）
- `mtd_flash_aarch64` — initramfs 下 MTD 读写助手
- `zx_recv` / `zx_recv.b64` — Telnet 出站 TCP 文件接收器
- `SHA256SUMS.txt`

## 本地编译（等价命令）

```bash
sudo apt install -y build-essential gcc-aarch64-linux-gnu binutils-aarch64-linux-gnu python3
make -C g7615av5/bootweb-src/bootweb clean
make -C g7615av5/bootweb-src/bootweb \
  bootweb-g7615av5.uImage ctl/zx_bootweb_ctl ctl/zx_bootweb_ctl_ponwrt \
  CROSS_COMPILE=aarch64-linux-gnu-
aarch64-linux-gnu-gcc -Os -static -Wall -Wextra -o dist/mtd_flash_aarch64 g7615av5/tools/mtd_flash.c
aarch64-linux-gnu-gcc -Os -Wall -Wextra -Werror -nostdlib -static -ffreestanding \
  -fno-pic -fno-pie -no-pie -fno-stack-protector \
  -fno-asynchronous-unwind-tables -fno-unwind-tables -Wl,--build-id=none \
  -o dist/zx_recv g7615av5/bootweb-src/windows-flasher/zx_recv.c
```
