# -*- coding: utf-8 -*-
"""OpenWrt 5 分区（旧 1.4.0）的 kexec 安装路径。

vendor 内核没有 legacy kexec_load，只有 kexec_file_load，而且 kexec_file_load
总是用 live FDT 生成新 DTB，无法注入 whole-flash DTB。因此这里使用一个只用于
安装流程的 7.3.6 诊断内核：它忽略 DTB 里的 read-only，使 mtd0/mtd1 在
initramfs 中可写，然后由 initramfs 写 env 和 bootweb，最后重启回原系统。

注意：Image-diag 只用于 5 分区安装，绝对不能作为日常固件发布。
"""

import shutil
import subprocess
from pathlib import Path

from f7005_env import (
    BOOTCMD_BOOTSTRAP, BOOTWEB_VAR, build_env, read_env_block,
)
from f7005_mtdrw import BACK, STAGE, WORK, upload

BASE = Path(__file__).resolve().parent
KIT = BASE / "kexec-kit"
IMAGE_DIAG = KIT / "Image-diag"
ROOT_TEMPLATE = KIT / "initramfs-5p-root"
KEXEC = KIT / "kexec"
KEXEC_LIBS = ("lib/libz.so.1", "lib/liblzma.so.5")


def _patch_env(pairs, endian):
    cmd = BOOTCMD_BOOTSTRAP.encode()
    web = BOOTWEB_VAR.encode()
    pairs = [(k, cmd if k == b"bootcmd" else web if k == b"bootweb" else v)
             for k, v in pairs]
    if not any(k == b"bootcmd" for k, _ in pairs):
        pairs.append((b"bootcmd", cmd))
    if not any(k == b"bootweb" for k, _ in pairs):
        pairs.append((b"bootweb", web))
    return build_env(pairs, endian)


def _build_initramfs(env_blob, bootweb_img, out):
    """把 env/bootweb 放进 5 分区 writer 模板，生成未压缩 cpio。"""
    root = WORK / "kexec-root"
    shutil.rmtree(root, ignore_errors=True)
    shutil.copytree(ROOT_TEMPLATE, root)
    (root / "env.bin").write_bytes(env_blob)
    shutil.copyfile(bootweb_img, root / "bootweb.img")
    (root / "do-write").touch()
    (root / "do-env-test").unlink(missing_ok=True)

    STAGE.mkdir(parents=True, exist_ok=True)
    with open(out, "wb") as f:
        find = subprocess.Popen(
            ["find", ".", "-print0"], cwd=root, stdout=subprocess.PIPE)
        cpio = subprocess.Popen(
            ["cpio", "--null", "-o", "-H", "newc"], cwd=root,
            stdin=find.stdout, stdout=f)
        find.stdout.close()
        cpio.communicate()
    if cpio.returncode:
        raise RuntimeError("生成 initramfs 失败")
    return out


def install_5p(d, bootweb_img):
    """在 5 分区 OpenWrt 上通过 kexec 写入 bootweb + env。"""
    for p in (IMAGE_DIAG, KEXEC, ROOT_TEMPLATE, bootweb_img):
        if not Path(p).exists():
            raise RuntimeError(f"缺少 kexec 安装文件: {p}")

    blob, pairs, endian = read_env_block(d.t)
    bak = BACK / f"env.orig.{__import__('time').strftime('%Y%m%d-%H%M%S')}.bin"
    bak.parent.mkdir(parents=True, exist_ok=True)
    bak.write_bytes(blob)
    print(f"env 已备份: {bak}")

    new_env = _patch_env(pairs, endian)
    initramfs = _build_initramfs(new_env, bootweb_img, STAGE / "initramfs-5p.cpio")

    print("上传 kexec 工具和诊断内核（约 18 MiB）...")
    d.t.run("rm -rf /tmp/f7005-kexec; mkdir -p /tmp/f7005-kexec/kit/lib", 30)
    for name in KEXEC_LIBS:
        upload(d.t, d.ip, d.port, KIT / name, f"/tmp/f7005-kexec/kit/{name}")
    upload(d.t, d.ip, d.port, KEXEC, "/tmp/f7005-kexec/kit/kexec")
    upload(d.t, d.ip, d.port, IMAGE_DIAG, "/tmp/f7005-kexec/Image")
    upload(d.t, d.ip, d.port, initramfs, "/tmp/f7005-kexec/initramfs.cpio")
    d.t.run("chmod +x /tmp/f7005-kexec/kit/kexec", 20)

    load = d.t.run(
        "cd /tmp/f7005-kexec && export LD_LIBRARY_PATH=$PWD/kit/lib && "
        "./kit/kexec -l --initrd=initramfs.cpio "
        "--mem-min=0x88000000 --mem-max=0x8f700000 Image; "
        "echo RC=$?; cat /sys/kernel/kexec_loaded", 300)
    print(load.strip())
    if "RC=0" not in load:
        raise RuntimeError("kexec 加载失败")
    if "1" not in load.split("RC=0", 1)[-1]:
        raise RuntimeError("kexec_loaded 不是 1")

    print("触发 kexec，设备将重启并用 initramfs 写入 bootweb/env...")
    try:
        d.t.run(
            "cd /tmp/f7005-kexec && export LD_LIBRARY_PATH=$PWD/kit/lib && "
            "./kit/kexec -f -e", 15)
    except Exception:
        pass
    print("已触发。initramfs 会回读校验；设备重启后请继续第 4/5 步。")
