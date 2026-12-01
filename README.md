# ZTE ZXHN F7005MV3 — ImmortalWrt 免拆刷机

本仓库记录 ZTE ZXHN F7005MV3（ZX279133，ARM64）刷入 ImmortalWrt 的完整方案、脚本和实机验证记录。

目前有两条路径：

1. **bootweb 网页刷机（推荐，已实机验证）**：U-Boot 先进入 bootweb，电脑访问 `192.168.9.1` 上传 `bootweb.bin`，由 bootweb 写入 rootfs/kernel（D840N 仍为 rootfs/dtb/kernel）。
2. **telnet + initramfs（旧路径，未完成真机验证）**：不拆机，用 telnet 写 kernel2 并引导 initramfs，再 sysupgrade。

两条路径都把 249 MiB 空间合并成 `kernel 16 MiB + ubi 233 MiB`；失败路径仍需要 TTL 救砖，所以“免拆”指正常流程，不是零风险。

## 仓库内容

```text
bootweb/            bootweb 源码、F7005 对齐文档、构建工具
zte133-openwrt/     OpenWrt 源码（独立 git 仓库，origin=codeup）
out/                本次构建产物（固件、bootweb 程序与刷机包）
docs/               刷机教程、评审与任务文档
flash-script/       免拆 telnet 刷机脚本（旧路径）
  f7005_menu.py     交互式菜单（旧路径入口）
  f7005_env.py      U-Boot env 读写工具
  f7005_mtdrw.py    telnet + mtdrw 底层工具
  zteonu_telnet.py  开启/固化 telnet（设备未开启 telnet 时用）
  tftp_server.py    极简 TFTP 服务端（U-Boot tftpboot 用）
mtdrw/              板上使用的 mtdrw 二进制及说明
```

刷机包约 17 MiB，完整固件约 15 MiB。

### 固件版本

本次实机验证的产物（ImmortalWrt 25.12.1 / Linux 7.3.6，目标 `zte_f7005mv3`）：

| 用途 | 文件 | 大小 | sha256 |
| --- | --- | --- | --- |
| bootweb 程序（裸数据） | `bootweb-f7005.bin` | 132,360 B | `fc965722…b78fcfd6` |
| bootweb 程序（uImage，写 others 尾部 `0x4C0000`） | `bootweb-f7005.img` | 132,424 B | `dbb4c2cd…eb6c7209` |
| bootweb 程序（含流式 UBI 生成，写 others 尾部 `0x4C0000`） | `bootweb-f7005-ubi.img` | 132,424 B | `dbb4c2cd…eb6c7209` |
| bootweb 网页刷机包 | `...-bootweb.bin` | 17,234,181 B（16.44 MiB） | `3d20c429…e0514fda` |
| initramfs（TFTP 救砖/临时系统） | `...-initramfs.itb` | 14,306,608 B（13.64 MiB） | `5e361549…d15f779` |
| sysupgrade（Linux 侧升级） | `...-squashfs-sysupgrade.bin` | 14,817,579 B（14.13 MiB） | `5008b8a1…51be9680` |

`bootweb.bin` 与 `sysupgrade.bin` 现在可以共用同一份标准 `sysupgrade.bin`：bootweb 遇到裸 squashfs root 会现场生成 `rootfs.ubi`，遇到预构建 UBI 则原样写入。Linux 侧 `sysupgrade` 继续使用同一份包。

## 开启 telnet（设备未开启时）

如果设备还没有 telnet，可以先用 `flash-script/zteonu_telnet.py` 通过 ONU 的 Web/工厂模式接口开启。它支持只开临时 telnet，也可以固化（`--solidify restart`，不重启设备）。

依赖 AES：

```bash
cd flash-script
python3 -m pip install pycryptodome
```

常用命令（账号密码和设备 MAC 换成你自己的）：

```bash
# 只开临时 telnet
python3 zteonu_telnet.py --ip 192.168.1.1 \
    --user <Web管理员账号> --pass '<Web管理员密码>' \
    --mac <ONU MAC> --adapt

# 开启并固化 telnet（root/Zte521，不重启设备）
python3 zteonu_telnet.py --ip 192.168.1.1 \
    --user <Web管理员账号> --pass '<Web管理员密码>' \
    --mac <ONU MAC> --adapt --solidify restart

# 图形界面（可选）
python3 zteonu_telnet.py serve --listen 127.0.0.1:8088
```

说明：

- `--adapt` 使用移动版工厂模式默认账号；电信/联通等版本请传实际的 Web 管理员账号密码，或去掉 `--adapt`；
- `--mac` 填光猫背面的 MAC，握手需要；
- 成功后用 `telnet 192.168.1.1` 验证，默认 `root / Zte521`；
- 不同固件版本可能失败，脚本只应在自己的设备上使用；
- `--solidify reboot` 会重启光猫，业务会短暂中断。

telnet 可用后，继续下面的“快速开始”。

## 刷机原理

### 1. 分区布局

设备 NAND 共 256 MiB，擦除块 128 KiB。最终 ImmortalWrt 采用与第三方固件一致的 5 分区布局（另加 whole flash 视图）：

| 偏移 | 大小 | 原厂 | 最终 ImmortalWrt（5 分区） |
| --- | --- | --- | --- |
| `0x0000000` | 256 MiB | 整片 NAND | whole flash（整片视图，可读写） |
| `0x0000000` | 3 MiB | u-boot | u-boot（保留，只读；env 在 `0x280000`，不单独建节点） |
| `0x0300000` | 2 MiB | others | others（只读；前 4 KiB 原厂数据，尾部 256 KiB 放 bootweb） |
| `0x0500000` | 2 MiB | parameter tags | parameter tags（保留，只读） |
| `0x0700000` | 16 MiB | wlan 余段 / usercfg / middle / kernel1 前段 | kernel |
| `0x1700000` | 233 MiB | kernel1 余段 / kernel2 / osgi / plugin_data | ubi（rootfs + overlay） |

`/proc/mtd` 中 `mtd0` 是整片 256 MiB 视图（可读写，供 `mtdrw`/`dd` 按绝对偏移访问），`mtd1` u-boot，`mtd2` others，`mtd3` parameter tags，`mtd4` kernel，`mtd5` ubi。bootweb 不再单独暴露，位于 others 尾部 `0x4C0000..0x500000`。脚本统一用 `/dev/mtd0` + 绝对偏移，避免分区编号差异。

> 2026-11-30 起 mtd3 label 由临时名 `bootflags` 改为原厂 `others`；bootweb 只接受 `others`，旧包需重新构建。

原厂没有 `mtdparts`，启动靠 `bootcmd=zxboot`；新内核的 DTB 使用固定分区，因此必须先把内核放到 `0x700000`、UBI 放到 `0x1700000`。

### 2. 启动链路（bootweb + FIT）

当前实机使用的 `bootcmd`：

```text
nand read 0x93000000 0x4c0000 0x40000; bootm 0x93000000;
nand read 0x88000000 0x700000 0x1000000; bootm 0x88000000
```

- 第一段把 `bootweb`（256 KiB @`0x4C0000`，others 尾部）读到 `0x93000000` 并执行；不按 Reset 时 bootweb 立即返回，继续下一段；
- 第二段读 `kernel`（FIT @`0x700000`）到 `0x88000000`，与内核解压区（`0x80200000` 向上）和 `fdt_high=0x84000000` 隔离，16 MiB 上限时也不会覆盖 FIT 源；FIT 内含 DTB，`bootm` 不需要额外参数；
- 该 U-Boot 不支持 `||`，只能用 `;` 顺序执行；也不支持 `nand erase.part`（mtdparts 未编入）。

进入 bootweb：

- 上电时按住 Reset 3 秒；
- 或串口执行 `nand read 0x93000000 0x4c0000 0x40000; bootm 0x93000000 serve`。

> `bootm` 会改写内存里的镜像；执行过一次普通 `bootm` 后必须重新 `nand read`，否则再带 `serve` 会报 `Wrong Image Format`。

### 3. bootweb 网页刷机（预构建 UBI 与 squashfs 现场生成均已实机验证）

bootweb 启动后设备地址为 `192.168.9.1`，电脑设为 `192.168.9.2/24`。

刷机包是普通 USTAR tar，目录 `sysupgrade-zte_f7005mv3/`，成员固定四个：

| 成员 | 要求 |
| --- | --- |
| `CONTROL` | 恰好 `BOARD=zte_f7005mv3\n` |
| `kernel` | FIT，≤16 MiB |
| `dtb` | 可选；5 分区表（whole flash 可有可无），仅用于校验 |
| `root` / `rootfs.ubi` | 裸 squashfs（标准 `sysupgrade.bin`）或预构建 `UBI#` 容器 |

`root` 是裸 squashfs 时，bootweb 在设备内存里按 libubigen 的格式**流式**生成 `rootfs.ubi`：逐 PEB 生成并写入，不再需要把整份 UBI 放进 RAM，因此整包只受 120 MiB 上传缓冲限制。`rootfs` 静态卷按 squashfs 实际大小取整到 LEB（约 59–60 LEB），`rootfs_data` 动态卷使用剩余空间（预留 42 PEB 给坏块，首启由 fstools 格式化）。生成参数：PEB 131072、page 2048、LEB 126976；7.5 MiB rootfs 对应约 60 LEB，`rootfs_data` 约 1760 LEB。整包末尾必须带 fwtool 元数据；生成流仍走原有跳坏块写入路径。预构建 `rootfs.ubi`（198 LEB/1614 LEB）仍按原方式写入。

网页/脚本流程：

1. `GET /api/state` 取 64 位 `token`，同时返回 `upload_capacity` 与 `max_squashfs_package`（均约 120 MiB，流式生成 UBI 不再占用额外缓冲）；
2. `POST /api/upload`，头带 `X-Bootweb-Token`，body 为整包；必须禁用 `Expect: 100-continue`；
3. 校验通过后状态为 `ready`，返回 `id`、`sha256` 和写入计划；
4. `POST /api/confirm`，body 为 `<id>\n<sha256>\n`；
5. 轮询 `/api/state` 到 `success`，再 `POST /api/reboot`。

F7005 写入顺序为 **rootfs.ubi → kernel**（D840N 仍为 rootfs.ubi → dtb → kernel）；root 会擦除整个 233 MiB UBI 区。

> 标准 `sysupgrade.bin` 现在可以直接给 bootweb：root 是裸 squashfs 时，bootweb 会现场生成 UBI 容器；也仍然接受预构建的 `rootfs.ubi`。Linux 侧 `sysupgrade` 行为不变。

旧 8 分区布局的实机结果：`mtd5=bootweb`、`mtd6=kernel`、`mtd7=ubi`；`rootfs_data` 1614 LEB，overlay 可用 178.7 MiB；系统为 ImmortalWrt 25.12.1 / Linux 7.3.6。新 5 分区布局实测：`mtd2=others`、`mtd4=kernel`、`mtd5=ubi`；rootfs 60 LEB、rootfs_data 1760 LEB（213.1 MiB），overlay 195.0 MiB、可用 190.2 MiB。

### 4. 本次接入遇到的问题

1. **TFTP 69 端口需要 root**：普通用户无法绑定 UDP 69，本次用 `sudo python3 flash-script/tftp_server.py out 69`。
2. **`nand erase.part` 不可用**：该 U-Boot 未编入 mtdparts 支持，写 bootweb 需用裸偏移 `nand erase 0x4c0000 0x40000` + `nand write 0x93000000 0x4c0000 0x20548`，再 `nand read 0x93000000 0x4c0000 0x40000; crc32 0x93000000 0x20548`（应为 `0xcfbc27e4`）。
3. **`bootm ... serve` 必须用新读入的镜像**：先执行普通 `bootm` 会改写 RAM，第二次 bootm 报 `Wrong Image Format`。
4. **fwtool CRC 口径**：bootweb 校验的是 `crc_run(..., 0xffffffff)`（无最终取反），不是标准 zlib 值；手工追加会 CRC mismatch，应使用 OpenWrt `staging_dir/host/bin/fwtool -I <meta.json> <tar>`。
5. **metadata 设备列表重复**：OpenWrt `append-metadata` 生成重复的 `zte,f7005mv3`；bootweb 现容忍完全相同的重复项，无需手工去重（缺失或冲突仍拒绝）。
6. **bootweb 报 `env needs_repair`**：`crc_ok/version_ok` 为 false，但 `bootcmd` 实际生效、系统正常启动；后续需核对 env 读取口径，避免误触发 env 修复覆盖 bootcmd。

### 5. env 位置与格式

env 位于 u-boot 分区 `mtd1` 的尾部、绝对偏移 `0x280000`，128 KiB，单副本：

- `[0:4]` 为**小端 CRC32**，覆盖后 `0x1FFFC` 字节；
- 数据区为 `key=value\0`，双 NUL 结束，其余补 `0x00`。

### 6. 单向窗口

`ubiformat /dev/mtd5`（`0x1700000..0x10000000`，233 MiB）会同时擦掉原厂 `kernel1/rootfs1/kernel2/rootfs2` 及 osgi1/osgi2/plugin_data。执行到这一步后，失败只能靠 TTL/编程器和事先备份恢复。

## 前置条件

- 设备已开启 telnet（未开启时先看“开启 telnet”一节）：`root / Zte521`（脚本内置，公开仓库前建议改为参数）；
- 主机与设备在同一网段（默认 `192.168.1.0/24`）；
- Python 3.10+；
- TTL 串口作为失败保险；
- 在 initramfs 刷机前尽量准备可用的原厂备份。

如果脚本运行在受限沙箱中，设备回连主机的 HTTP 端口会被拦截。此时请把 `flash-script` 放到普通终端执行，或授予非沙箱权限。

## 旧路径：telnet + initramfs（保留作回退）

以下流程未在本机完成真机验证，仅作为没有 TTL/bootweb 时的备用方案。

```bash
cd flash-script
python3 f7005_menu.py
```

菜单按步骤引导，任何一步都可以单独重跑：

| 步骤 | 内容 | 说明 |
| --- | --- | --- |
| 1 | 自检/巡检 | 检查镜像、telnet、`/proc/mtd`、空间 |
| 2 | 备份 env | 备份到 `back/env.orig.<时间>.bin`，并计算 u-boot 3 MiB 指纹；选择 `1`（已有全片备份）或 `2`（无备份，接受风险） |
| 3 | 上传 initramfs | 单次 `wget` 到 `/upgtempfile/initramfs.bin`，每 0.5 秒轮询文件大小显示进度 |
| 4 | 写 kernel2 | 擦 `0x3F00000` 起 40 MiB，按 2 MiB 分块写入并显示进度，最后回读 md5 |
| 5 | 写 bootcmd | 写前自动备份当前 env，写入后回读校验 CRC |
| 6 | 重启 | 等待 `80/22/7681`，浏览器打开 `http://192.168.1.1` 上传 1.4.0 sysupgrade |

第 6 步之后由用户在浏览器里完成 sysupgrade，脚本不再介入。

### 刷机时需要注意

- 第 4 步只覆盖 `kernel2`，`kernel1/rootfs1` 不动，仍可用 `zxboot` 回原厂；
- 第 5 步 env 是单副本，写坏就没有自动回退；
- 第 6 步进入 initramfs 后，先确认 `/proc/mtd` 是 `kernel=01000000`、`ubi=0e800000`，再刷固件；
- `ubiformat`/`sysupgrade` 期间不要断电。

## 命令行工具

### f7005_menu.py

推荐入口，封装了 telnet 登录、上传、写入、校验的完整流程。

### f7005_mtdrw.py

只做 telnet 能可靠完成的事，所有写操作都需要 `--i-have-ttl`。

```bash
python3 f7005_mtdrw.py probe
python3 f7005_mtdrw.py upload ./initramfs.itb /upgtempfile/initramfs.bin
python3 f7005_mtdrw.py erase 0x3F00000 0x2800000 --i-have-ttl
python3 f7005_mtdrw.py write 0x3F00000 /upgtempfile/initramfs.bin \
    --len 40924236 --erase --i-have-ttl
python3 f7005_mtdrw.py read 0x3F00000 0x2800000
python3 f7005_mtdrw.py write-initramfs ./initramfs.itb --i-have-ttl
python3 f7005_mtdrw.py write-kernel ./kernel.bin --i-have-ttl
```

### f7005_env.py

```bash
python3 f7005_env.py show                  # 解析并校验 env
python3 f7005_env.py backup                # 备份到 back/
python3 f7005_env.py set-bootcmd           # 预览默认 bootcmd
python3 f7005_env.py set-bootcmd --write --i-have-ttl
python3 f7005_env.py restore back/env.orig.<时间>.bin --write --i-have-ttl
```

写操作会先备份当前 env，写完回读 md5 和 bootcmd。

### mtdrw

板上二进制，接口见 [mtdrw/README.md](mtdrw/README.md)。

```text
mtdrw <erase|write|read|info> <dev> [off] [len] [file]
```

注意：`write` 不擦除；`erase` 的偏移和长度必须是 erasesize 整数倍；U-Boot 等只读分区在内核侧不可写。

## 回退与救砖

| 阶段 | 回退方式 |
| --- | --- |
| 第 4 步后、第 5 步前 | 重启仍进原厂；`kernel1` 未动 |
| 第 5 步后、`ubiformat` 前 | `f7005_env.py restore back/env.orig.*.bin --write --i-have-ttl`，或 `set-bootcmd --value zxboot` |
| `ubiformat` 之后 | TTL/编程器 + 原厂全片备份 |

脚本只备份 env 和计算 u-boot 指纹，**不自动做 256 MiB 全片备份**。如 initramfs 的 SSH 可用，可在刷机前拉取：

```bash
ssh root@192.168.1.1 'dd if=/dev/mtd0 bs=64k' > back/mtd0.orig.bin
ls -l back/mtd0.orig.bin      # 应为 268435456
```

## 已验证 / 未验证

已在 F7005MV3 实机验证：

- 旧 8 分区布局：bootweb 写入 `0x700000`、网页服务 `192.168.9.1`、root/kernel 两步写入、FIT 启动、UBI rootfs/rootfs_data、overlay 178.7 MiB；
- 标准 `sysupgrade.bin`（裸 squashfs root）在线生成 UBI 后刷写成功（旧布局：rootfs 60 LEB / rootfs_data 1752 LEB，overlay 189.3 MiB）；
- 5 分区布局（bootweb @`0x4C0000`、kernel @`0x700000`、ubi @`0x1700000`）实机刷写成功：`/proc/mtd` 为 whole flash + 5 分区，`rootfs_data` 1760 LEB，overlay 可用 190.2 MiB；
- bootweb 加载地址改为 `0x93000000`、上传缓冲 120 MiB 后，旧 1.4.0 包（36,229,421 B，5 节点 DTB）已实机完整写入：上传 `ready` 后 `rootfs.ubi 30,146,560 B → kernel 7,282,324 B`，擦除/写入/回读校验 `2/2 success`，重启进入 7.3.4 系统，`/proc/mtd` 5 节点，`/dev/ubi0_1` overlay 可用 171.4 MiB，bootweb 自身 sha256 未变；
- 缺 `dtb` 成员时从 FIT 内嵌 DTB 提取；分区名已改回原厂 `others`。

旧 telnet 路径已验证：telnet 登录、env 解析与 CRC、`/upgtempfile` 上传、菜单第 1/2 步。

**尚未验证：**

- 旧 telnet 路径的第 4–6 步（写 kernel2、bootcmd 回退、initramfs 刷机）；
- bootweb 报 `env needs_repair` 的原因；
- `bootweb.bin` 的 Makefile 集成（目前手工生成）。

第一次操作时请保持 TTL 可用，并记录 `/proc/mtd`、写入校验结果和启动日志。

## 风险

1. `bootm` 对坏镜像必须返回失败，`;` 后面的回退才会执行；如果直接复位，回退不生效。
2. env 单副本 128 KiB，写坏只能 TTL。
3. `ubiformat` 后原厂 kernel1/2 被擦除，没有全片备份就无法软件回退。
4. 光猫属于运营商资产，拆机/刷机可能影响保修、PON 认证和业务下发，请自行确认合规性。
5. 脚本内硬编码了设备地址和 telnet 密码，公开仓库前建议改为环境变量或命令行参数。

## 相关文档

- [刷机教程（TTL/initramfs 详细版）](docs/ZTE-ZXHN-F7005MV3-ImmortalWrt-刷机教程.md)
- [bootweb F7005 对齐文档（分区/包格式）](bootweb/docs/F7005-THIRD-PARTY-ZTE133-ALIGN-20261130.md)
- [bootweb 接入任务清单与实机记录](zte133-openwrt/docs/BOOTWEB-P0-P2-TASKS-2026-11-30.md)
- [固件源码评审](zte133-openwrt/docs/REVIEW-2026-11-30.md)
- [Telnet 方案评审](flash-script/REVIEW-telnet-flash.md)
- [mtdrw 使用说明](mtdrw/README.md)
