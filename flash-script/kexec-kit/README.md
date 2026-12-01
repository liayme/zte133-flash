# kexec 免刷机试启动工具包（aarch64 / musl）

从 skd840n 仓库 `zx133-build/tools`、`zx133-build/templates` 取出的可带走版本。
用途：在**不写 flash**的前提下，用 kexec 把目标机跳到另一个内核做试启动；断电即可回到原系统。
本包只含加载器，**不含内核 Image / DTB**，这两个文件由各现场自备。

## 内容

| 文件 | 作用 |
| --- | --- |
| `kexec` | kexec-tools 2.0.31（Alpine v3.22, aarch64/musl，已在 SK-D840N 上验证可运行） |
| `lib/libz.so.1`、`lib/liblzma.so.5` | `kexec` 依赖的两个 .so；用 `LD_LIBRARY_PATH` 加载，不写进设备 rootfs |
| `trial-kx.tgz` | 上面三项的打包版（板端解到 `/tmp/trial` 即可） |
| `trial-kexec.sh` | 板端脚本：加载并跳到主线内核（免刷机试启动） |
| `ctl-kexec.sh` | 板端脚本：控制轮，kexec 当前厂商内核 + 活体 DTB，带 `ctltag` 标记 |
| `ctl-exec.sh` | 板端脚本：延迟执行控制轮跳转（内含 `kexec -f --exec`） |
| `getkexec.sh` | PC 侧脚本：从 Alpine 源重新组装 kexec + 两个 .so |

## 适用条件

- 目标机为 **aarch64**，用户态是 **musl**（OpenWrt / ImmortalWrt / 厂商 busybox 均可）。
- 当前运行的内核开了 `CONFIG_KEXEC`（否则 `kexec --load` 会直接报错）。
- 有 root 权限；设备上不需要编译工具，也不需要 WAN。

## 用法 A：试启动备用内核（trial-kexec.sh）

1. 在 PC 上把整个目录和你的内核文件放到同一目录（板端为 `/tmp/trial`）：

```
scp -O -i ~/.ssh/id_onu -r kexec-kit/* root@<设备IP>:/tmp/trial/
```

设备没有 sftp-server，`scp` 必须加 `-O`；或者 `cat 文件 | ssh root@IP "cat > /tmp/trial/文件"`。

2. 目录里需要：`kexec`（或 `trial-kx.tgz`）、`trial-Image.gz`、`trial-dtb.bin`。
   可选 `trial-initramfs.cpio.gz`（打了补丁的 RAM rootfs）。

3. 上板执行：

```
ssh root@<设备IP> sh /tmp/trial/trial-kexec.sh              # 加载并 5 秒后跳转
ssh root@<设备IP> KEXEC_ARGS=--load sh /tmp/trial/trial-kexec.sh   # 只加载，手动 --exec
```

常用环境变量：

- `D=/tmp/trial`：板端工作目录
- `CMDLINE='root=/dev/ram0 rw console=ttyAMA0,115200'`：新内核命令行
- `TRIALTAG=...`：写入 cmdline 的新鲜度标记，方便 pstore/ramoops 回读时区分是哪一轮
- `PC=<PC IP>`：缺文件时通过 HTTP 拉取（配合 `python -m http.server`）

跳转后如果新系统无声，**直接断电**：flash 一个字节都没动，原系统会回来。

> `trial-kexec.sh` 默认带 `--mem-min=0x88000000 --mem-max=0x9b000000`，是 SK-D840N
> 为了避免新内核压到 ramoops 区而设的；换板子若内存布局不同，改这两项。

## 用法 B：控制轮（仅 SK-D840N 厂商 4.19 适用）

目的：先证明「kexec 交接本身」没问题，再判断主线内核的问题。

1. 板端目录 `/tmp/ctl` 放：`kexec`、`lib/`（或解开 `trial-kx.tgz`）、
   `Image`（当前厂商内核，可从 `/dev/mtd2` 的 uImage 体解出）、
   `fdt`（`cat /sys/firmware/fdt > fdt`，带 U-Boot fixup 的活体 DTB）。
2. `sh /tmp/ctl/ctl-kexec.sh`：只加载，不执行；打印 `kexec_loaded`。
3. 跳转：

```
ssh root@<设备IP> 'DELAY=150 CTLTAG=K1 setsid sh /tmp/ctl/ctl-exec.sh &'
```

跳转成功判据：板子回来后 `/proc/cmdline` 里出现 `ctltag=K1`。
`MASK=1` 会同时清掉 CRM 复位路由寄存器 `0x10e10208`（不自动回滚，需手动断电）；
默认 `MASK=0` 保留厂商值，失败由看门狗自动复位回原系统。

注意：`ctl-exec.sh` 里的 `-f` 不能去掉。OpenWrt 有 `/sbin/shutdown`，不带 `-f` 的
`kexec --exec` 会变成普通 reboot，看起来像跳转失败。

## F7005MV3 5 分区安装（f7005_menu.py 自动使用）

旧 1.4.0 固件只有 5 个 MTD 分区，`mtd0(u-boot)`、`mtd1(others)` 是只读，且 vendor
内核只支持 `kexec_file_load`，会忽略 `--dtb` / `--command-line`。因此额外提供：

| 文件 | 作用 |
| --- | --- |
| `Image-diag` | 7.3.6 诊断内核，只改了 `ofpart_core.c`：忽略 DTB 的 `read-only`，让 mtd0/mtd1 在 initramfs 中可写 |
| `initramfs-5p-root/` | 5 分区 writer 模板（静态 init + mtdrw），运行时由 `f7005_kexec.py` 放入 env/bootweb 并打包成 **未压缩 cpio** |

`Image-diag` 仅用于安装 bootweb/env，**不能作为日常固件发布**。它只运行在 kexec
内存中，写完自动重启回原系统。

板端手动验证（PC 上 `python3 -m http.server` 提供文件）：

```
cd /tmp/f7005-kexec
export LD_LIBRARY_PATH=$PWD/kit/lib
./kit/kexec -l --initrd=initramfs-5p.cpio \
  --mem-min=0x88000000 --mem-max=0x8f700000 Image
./kit/kexec -f -e
```

initramfs 串口会打印 `mtd0 flags=0x400`、`write+verify ok` 和 `ALL OK`；不写 flash
时可直接断电。`kexec_file_load` 不支持 legacy `-c`，不要加 `-c`。

## 重新组装 kexec（换 PC / 换 Alpine 版本时）

```
sh getkexec.sh [输出目录]        # 默认 staging/trial，产出 kexec + lib + trial-kx.tgz
PROXY='-x http://127.0.0.1:10808' sh getkexec.sh   # 需要代理时覆盖
```

脚本会校验三个 .apk 的 sha256。若 Alpine 源里的版本号已变，按报错改脚本顶部的
`VER`/`*_APK`/`SUMS`，并把解包路径里的 `libz.so.1.4`、`liblzma.so.5.8.4` 同步改掉。

## 完整性

```
sha256sum -c sha256sums-kit
```
