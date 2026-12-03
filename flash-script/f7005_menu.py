#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""F7005MV3 一次性 bootstrap 菜单（安装 bootweb）

前提：telnet root/Zte521 可用，设备处于原厂或 bootweb 缺失状态。
作用：自检 → 备份 env/指纹 → 写 bootweb 到 others 尾部 0x4C0000 →
写 env 引导参数 → 重启进 bootweb。
原厂 / OpenWrt 6 分区走 whole flash；OpenWrt 5 分区走 kexec 临时诊断内核，
不需要先升级到 6 分区。

日常刷机不再用本菜单：进入 bootweb 后，在浏览器打开
  http://192.168.9.1 上传刷机包即可。

写 NAND / 写 env 前必须输入 YES，失败只能 TTL 救砖。

运行环境：Python 3.8+（全平台）；主机侧 cpio 打包已内置，
5 分区 kexec 路径只需设备端可执行 ARM64 kexec，Windows 同样可用。
"""

from __future__ import annotations

import hashlib
import os
import re
import socket
import time
from dataclasses import dataclass
from pathlib import Path

from f7005_env import (
    BOOTCMD_BOOTSTRAP, BOOTWEB_VAR, ENV_OFF, Dev, build_env,
    read_env_block, write_env_block,
)
from f7005_kexec import install_5p
from f7005_mtdrw import (
    BACK, find_mtd, md5, mtd_rows, mtd_writable, require_whole, sha256, upload,
    whole_flash, write_range,
)

BASE = Path(__file__).resolve().parent
FW_DIR = BASE.parent / "out"
BOOTWEB_OFF = 0x4C0000
BOOTWEB_LEN = 0x40000
BLANK_MD5 = hashlib.md5(b"\xff" * BOOTWEB_LEN).hexdigest()
# bootweb 已内置 N19/N22 白名单；未知指纹仍放行，但页面会显示 warn。
# 逐机编译的镜像请用 F7005_BASE_SHA256 覆盖。
F7005_BASES = tuple(x for x in (
    os.environ.get("F7005_BASE_SHA256", ""),
    "becab8d8baae720bfd80600863f9272bf2431632aa5245935bc27df861539ae0",  # N19
    "8b8a9c40d6a3834b01900cb551d4c5194e27b226f6a9fb6ed9dee474ae7b4940",  # N22
) if x)


@dataclass
class State:
    probed: bool = False
    backed_up: bool = False
    blank: bool = False
    fp_ok: bool = False
    bootweb: bool = False
    env: bool = False
    kind: str = ""              # stock / openwrt6 / openwrt5 / unknown
    whole_writable: bool = False
    bootweb_same: bool = False
    bootweb_img: Path | None = None
    bootweb_sig: tuple | None = None
    kexec: bool = False


S = State()
CONN = "telnet"


def select_connection():
    global CONN
    print("\n连接方式：")
    print(" [1] 原厂 telnet（23，root/Zte521）")
    print(" [2] OpenWrt SSH（22，root）")
    while True:
        c = input("选择 [1/2]（回车=1）: ").strip() or "1"
        if c in ("1", "2"):
            CONN = "telnet" if c == "1" else "ssh"
            os.environ["F7005_TRANSPORT"] = CONN
            return


def find_one(patterns):
    for pattern in patterns:
        for base in (FW_DIR, BASE):
            hits = sorted(base.glob(pattern))
            if hits:
                return hits[0]
    return None


def ask_path(title, default):
    print(f"\n{title}")
    print(f"  默认: {default}")
    s = input("  路径（回车用默认）: ").strip()
    p = Path(s).expanduser() if s else default
    if not p or not p.is_file():
        print(f"  !! 文件不存在: {p}")
        return None
    print(f"  {p}  {p.stat().st_size} B  sha256={sha256(p)[:16]}...")
    return p


def confirm(what):
    print("\n!! " + what)
    print("!! 写坏只能 TTL 救砖。")
    return input("输入大写 YES 继续: ").strip() == "YES"


def wait_port(host, port, timeout):
    end = time.time() + timeout
    while time.time() < end:
        try:
            socket.create_connection((host, port), 2).close()
            return True
        except OSError:
            time.sleep(2)
    return False


def require_installable():
    if S.kind in ("stock", "openwrt6") and S.whole_writable:
        return True
    if S.kind == "openwrt5":
        return True
    print("!! 当前环境不能安装 bootweb：请先执行第 1 步，"
          "或按提示自行升级到 6 分区固件")
    return False


def step1():
    print("\n== 1 自检 / 巡检 ==")
    img = find_one(["bootweb-f7005-ubi.img", "bootweb-f7005*.img", "bootweb*.img"])
    if img and img.is_file():
        print(f"bootweb  {img.name}  {img.stat().st_size} B  "
              f"sha256={sha256(img)[:16]}...")
    else:
        print("bootweb  未找到")
    S.bootweb_img = img if img and img.is_file() else None
    S.bootweb_sig = ((img.stat().st_size, img.stat().st_mtime_ns)
                     if S.bootweb_img else None)

    d = Dev()
    try:
        rows = mtd_rows(d.t)
        for row in rows:
            print(f"{row['dev']:<12} size=0x{row['size']:x} "
                  f"erasesize=0x{row['erasesize']:x} \"{row['label']}\"")
        print(d.t.run("df -k /tmp", 20))

        release = d.t.run("cat /etc/openwrt_release 2>/dev/null", 10)
        is_openwrt = "DISTRIB_ID" in release or "OpenWrt" in release
        print(f"系统: {'OpenWrt' if is_openwrt else '原厂/未知'}")

        whole = whole_flash(d.t)
        others = find_mtd(d.t, "others")
        uboot = find_mtd(d.t, "u-boot")
        if not whole:
            if is_openwrt and others and uboot:
                S.kind = "openwrt5"
                S.kexec = True
                S.whole_writable = False
                print("\n检测到 OpenWrt 5 分区（/proc/mtd 无 whole flash）。")
                print("将使用 kexec 临时内核写入 bootweb/env，不需要升级到 6 分区。")
                print(f"u-boot: {uboot['dev']}   others: {others['dev']}")
                boot_dev, boot_off = others["dev"], 0x1C0000
                ub_dev, ub_off = uboot["dev"], 0
            else:
                S.kind = "unknown"
                print("\n!! 没有 `whole flash`，且不是 OpenWrt；请走 TTL/U-Boot 控制台。")
                return
        else:
            S.kind = "openwrt6" if is_openwrt else "stock"
            S.whole_writable = mtd_writable(d.t, whole["dev"])
            print(f"whole flash: {whole['dev']}  可写={'yes' if S.whole_writable else 'NO'}")
            print(f"others     : {others['dev'] if others else '未找到'}")
            if not S.whole_writable:
                print("!! whole flash 不可写，无法从 Linux 写 bootweb/env；请走 U-Boot 控制台")
                return
            boot_dev, boot_off = whole["dev"], BOOTWEB_OFF
            ub_dev, ub_off = whole["dev"], 0

        img_size = S.bootweb_img.stat().st_size if S.bootweb_img else 0
        out = d.t.run(
            f"/tmp/mtdrw read {boot_dev} {boot_off:#x} {BOOTWEB_LEN:#x} "
            f"/tmp/bw_chk.bin; md5sum /tmp/bw_chk.bin; "
            f"rm -f /tmp/bw_chk.bin", 120)
        m = re.search(r"[0-9a-f]{32}", out)
        region_md5 = m.group(0) if m else ""
        expected_md5 = ""
        if S.bootweb_img and img_size:
            expected_md5 = hashlib.md5(
                S.bootweb_img.read_bytes().ljust(BOOTWEB_LEN, b"\xff")).hexdigest()
        S.blank = bool(region_md5 and region_md5 == BLANK_MD5)
        S.bootweb_same = bool(expected_md5 and region_md5 == expected_md5)
        print(f"bootweb 区 0x{boot_off:x}..0x{boot_off + BOOTWEB_LEN:x}: "
              f"{'已是当前镜像' if S.bootweb_same else ('全 0xFF' if S.blank else '其他数据')}")

        out = d.t.run(
            f"/tmp/mtdrw read {ub_dev} {ub_off:#x} 0x20000 /tmp/fp.bin; "
            f"sha256sum /tmp/fp.bin; rm -f /tmp/fp.bin", 120)
        m = re.search(r"[0-9a-f]{64}", out)
        fp = m.group(0) if m else "?"
        S.fp_ok = fp in F7005_BASES
        print(f"U-Boot 指纹 0x0..0x20000: {fp}")
        print(f"bootweb 已知指纹          : {', '.join(x[:8] + '...' for x in F7005_BASES)}  "
              f"{'OK' if S.fp_ok else 'UNKNOWN（bootweb 会放行并在页面显示 warn）'}")
        S.probed = True
    finally:
        d.close()


def step2():
    print("\n== 2 备份 env / 指纹 ==")
    if not require_installable():
        return
    d = Dev()
    try:
        blob, pairs, endian = read_env_block(d.t)
        cur = next((v.decode("latin1") for k, v in pairs if k == b"bootcmd"), "<none>")
        print(f"当前 bootcmd: {cur}")
        if S.kind == "stock" and cur != "zxboot":
            print("!! 原厂机器的 bootcmd 已不是 zxboot；这份备份不是原厂值")
        bak = BACK / f"env.orig.{time.strftime('%Y%m%d-%H%M%S')}.bin"
        bak.parent.mkdir(parents=True, exist_ok=True)
        bak.write_bytes(blob)
        print(f"env 已备份: {bak}  md5={md5(bak)}")

        if S.kind == "openwrt5":
            uboot = find_mtd(d.t, "u-boot")
            if not uboot:
                print("!! 找不到 u-boot MTD 节点")
                return
            ub_dev, ub_len = uboot["dev"], min(uboot["size"], 0x300000)
        else:
            whole = require_whole(d.t)
            ub_dev, ub_len = whole["dev"], 0x300000
        out = d.t.run(
            f"/tmp/mtdrw read {ub_dev} 0x0 {ub_len:#x} /tmp/uboot.bin; "
            f"md5sum /tmp/uboot.bin; rm -f /tmp/uboot.bin", 120)
        m = re.search(r"[0-9a-f]{32}", out)
        print("u-boot 3 MiB 指纹:", m.group(0) if m else "?")
    finally:
        d.close()
    print("\n注意：以上只是 env 备份 + u-boot 指纹，不是全片备份。")
    print("  1 = 我已经有可用的全片备份")
    print("  2 = 没有全片备份，接受风险继续")
    ans = input("请选择 [1/2]: ").strip()
    if ans in ("1", "2"):
        S.backed_up = True
    else:
        print("!! 未选择，第 2 步未完成")


def step3():
    print("\n== 3 写 bootweb 到 others 尾部 ==")
    if not require_installable():
        return
    if not S.backed_up:
        print("!! 请先完成第 2 步")
        return
    p = S.bootweb_img or ask_path("bootweb 镜像（uImage）", None)
    if not p:
        return
    sig = (p.stat().st_size, p.stat().st_mtime_ns)
    same_file = p == S.bootweb_img and sig == S.bootweb_sig
    if S.bootweb_same and same_file and S.kind != "openwrt5":
        print("bootweb 区已是当前镜像，跳过写入。")
        S.bootweb = True
        return
    size = p.stat().st_size
    if size > BOOTWEB_LEN:
        print(f"!! 镜像 {size} B 超过 bootweb 区 {BOOTWEB_LEN} B（256 KiB）")
        return
    with open(p, "rb") as f:
        magic = f.read(4)
    if magic != b"\x27\x05\x19\x56":
        print(f"!! 不是 legacy uImage（magic={magic.hex()}）；"
              "请用 bootweb-f7005-ubi.img，不要用裸 .bin")
        return
    if not S.blank:
        print("!! bootweb 区不是全 0xFF，可能已有其他数据。")
        if input("确认覆盖请输入 YES: ").strip() != "YES":
            return
    if not S.fp_ok:
        print("!! 设备 U-Boot 指纹不在已知白名单（N19/N22）。")
        print("   bootweb 仍会放行，但页面会显示 warn；是否继续由你判断。")
        if input("确认继续请输入 UNKNOWN: ").strip() != "UNKNOWN":
            return
    if not confirm(f"擦除 0x{BOOTWEB_OFF:x} 起 256 KiB，并写入 {p.name}"):
        return

    if S.kind == "openwrt5":
        d = Dev()
        try:
            install_5p(d, p)
            S.bootweb = True
            S.env = True
            print("kexec 安装流程已触发：initramfs 会写入 bootweb 和 env 并回读校验。")
            print("设备重启后请继续第 5 步进入 bootweb。")
        finally:
            d.close()
        return

    d = Dev()
    try:
        dev = require_whole(d.t, for_write=True)["dev"]
        upload(d.t, d.ip, d.port, p, "/tmp/bootweb.img")
        out = write_range(d.t, BOOTWEB_OFF, "/tmp/bootweb.img", size, True, dev, "/tmp")
        if md5(p) not in out:
            print("!! 回读 md5 不一致")
            return
        print("bootweb 写入并回读校验成功")
        S.bootweb = True
    finally:
        d.close()


def step4():
    print("\n== 4 写 env 引导参数 ==")
    if not require_installable():
        return
    if S.kind == "openwrt5":
        if S.env:
            print("5 分区：env 已由第 3 步的 kexec 流程写入，无需重复。")
        else:
            print("5 分区：请先执行第 3 步；kexec 流程会同时写 bootweb 和 env。")
        return
    if not S.bootweb:
        print("!! 本会话未记录第 3 步完成；请确认 bootweb 已写入")
    d = Dev()
    try:
        blob, pairs, endian = read_env_block(d.t)
        old = next((v.decode("latin1") for k, v in pairs if k == b"bootcmd"), "<none>")
        old_web = next((v.decode("latin1") for k, v in pairs if k == b"bootweb"), "")
        want = BOOTCMD_BOOTSTRAP
        print("old bootcmd:", old)
        print("new bootcmd:", want)
        print("bootweb   :", BOOTWEB_VAR)
        if old == want and old_web == BOOTWEB_VAR:
            print("bootcmd / bootweb 已一致，跳过写入。")
            S.env = True
            return
        if not confirm(f"写 U-Boot 环境块 {ENV_OFF:#x}（单副本）"):
            return

        cmd = want.encode()
        web = BOOTWEB_VAR.encode()
        pairs = [(k, cmd if k == b"bootcmd" else v) for k, v in pairs]
        if not any(k == b"bootcmd" for k, _ in pairs):
            pairs.append((b"bootcmd", cmd))
        pairs = [(k, web if k == b"bootweb" else v) for k, v in pairs]
        if not any(k == b"bootweb" for k, _ in pairs):
            pairs.append((b"bootweb", web))

        patched = build_env(pairs, endian)
        bak = BACK / f"env.orig.{time.strftime('%Y%m%d-%H%M%S')}.bin"
        bak.write_bytes(blob)
        print(f"原 env 已备份: {bak}")
        write_env_block(d.t, d.ip, d.port, patched)

        _, after, _ = read_env_block(d.t)
        got = next(v.decode("latin1") for k, v in after if k == b"bootcmd")
        got_web = next((v.decode("latin1") for k, v in after if k == b"bootweb"), "")
        if got != want or got_web != BOOTWEB_VAR:
            print("!! 回读校验不一致")
            return
        print("env 写入并回读校验成功")
        S.env = True
    finally:
        d.close()


def step5():
    print("\n== 5 重启进 bootweb ==")
    if not require_installable():
        return
    print("""
进入 bootweb 的操作：
  1. 电脑网线接光猫 LAN；
  2. 设备重启、当lan灯闪烁时，立即按住 Reset 3-4 秒，此时lan灯常亮；
  3. 把电脑设为 192.168.9.2/24；
  4. 浏览器打开 http://192.168.9.1。
  A、接下来准备重启系统，请记住上面步骤！
""")
    d = Dev()
    try:
        _, pairs, _ = read_env_block(d.t)
        cmd = next((v.decode("latin1") for k, v in pairs if k == b"bootcmd"), "<none>")
        print("当前 bootcmd:", cmd)
        if "0x4c0000" not in cmd.lower():
            print("!! 当前 bootcmd 不含 0x4c0000，重启后不会执行 bootweb；请先完成第 4 步")
            if not confirm("仍要重启？"):
                return
        if not confirm("现在重启设备，并按上面第 3 步按住 Reset"):
            return
        d.t.reboot()
        time.sleep(1)
    except Exception as e:
        print("!! 重启前读取 env 失败:", e)
        return
    finally:
        try:
            d.close()
        except Exception:
            pass

    try:
        input("设备重启、LAN 灯重新亮起/闪烁后，按住 Reset 3-4 秒再松开；"
              "完成后按回车开始检测 ...")
    except (EOFError, KeyboardInterrupt):
        print()
    print("检测 192.168.9.1:80，请先把电脑设为 192.168.9.2/24 ...")
    if wait_port("192.168.9.1", 80, 120):
        print("bootweb 已就绪: http://192.168.9.1")
    else:
        print("未检测到 192.168.9.1:80。请检查：")
        print("  - 电脑地址是否为 192.168.9.2/24")
        print("  - 是否在设备启动、LAN 灯亮起时按住 Reset 3-4 秒")
        print("  - 仍不行就断电重上电，再按住 Reset 3-4 秒")
    print("\n下一步（电脑设为 192.168.9.2/24）：")
    print("  1. 浏览器打开 http://192.168.9.1")
    print("  2. 选择 out/ 里的 sysupgrade 包上传并确认")
    print("  3. 等待写入完成并重启")
    print("本菜单到此结束。")


ACTIONS = {"1": step1, "2": step2, "3": step3, "4": step4, "5": step5}


def mark(v):
    return "OK" if v else "--"


def menu():
    print("F7005MV3 bootweb bootstrap 菜单")
    try:
        select_connection()
    except (EOFError, KeyboardInterrupt):
        print()
        return
    host = os.environ.get("F7005_HOST", "192.168.1.1")
    print(f"连接: {CONN}  {host}")
    while True:
        print("\n" + "-" * 48)
        print(f"环境: {S.kind or '未检测'}  "
              f"{'kexec 写入' if S.kind == 'openwrt5' else ('whole flash: ' + ('可写' if S.whole_writable else '不可写/无'))}")
        print(f" [1] 自检/巡检        [{mark(S.probed)}]")
        print(f" [2] 备份 env/指纹     [{mark(S.backed_up)}]")
        print(f" [3] 写 bootweb        [{mark(S.bootweb)}]")
        print(f" [4] 写 env 引导参数   [{mark(S.env)}]")
        print(" [5] 重启进 bootweb")
        print(" [q] 退出")
        try:
            c = input("\n选择: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if c == "q":
            return
        if c in ACTIONS:
            try:
                ACTIONS[c]()
            except KeyboardInterrupt:
                print("\n已取消。")
            except Exception as e:
                if os.environ.get("F7005_DEBUG"):
                    raise
                print(f"!! 出错: {e}")


if __name__ == "__main__":
    menu()
