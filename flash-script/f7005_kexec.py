# -*- coding: utf-8 -*-
"""OpenWrt 5 分区（旧 1.4.0）的 kexec 安装路径。

vendor 内核没有 legacy kexec_load，只有 kexec_file_load，而且 kexec_file_load
总是用 live FDT 生成新 DTB，无法注入 whole-flash DTB。因此这里使用一个只用于
安装流程的 7.3.6 诊断内核：它忽略 DTB 里的 read-only，使 mtd0/mtd1 在
initramfs 中可写，然后由 initramfs 写 env 和 bootweb，最后重启回原系统。

注意：Image-diag 只用于 5 分区安装，绝对不能作为日常固件发布。
"""

import os
import shutil
import time
from pathlib import Path

from bootweb_env import (
    BOOTCMD_BOOTSTRAP, BOOTWEB_VAR, build_env, read_env_block,
)
from bootweb_mtdrw import BACK, STAGE, WORK, upload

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


_EXEC_NAMES = ("init", "mtdrw")


def _newc_entry(name, mode, data, ino, mtime):
    """生成一条 SVR4 newc cpio 记录（不依赖系统 cpio）。"""
    name_b = name.encode() + b"\0"
    nlink = 2 if mode & 0o040000 else 1
    header = "".join((
        "070701",
        f"{ino:08x}", f"{mode:08x}",
        "00000000", "00000000", f"{nlink:08x}", f"{int(mtime):08x}",
        f"{len(data):08x}",
        "00000000", "00000000", "00000000", "00000000",
        f"{len(name_b):08x}", "00000000",
    )).encode()
    entry = header + name_b
    entry += b"\0" * ((4 - len(entry) % 4) % 4)
    entry += data
    entry += b"\0" * ((4 - len(entry) % 4) % 4)
    return entry


def _write_newc(root, out_path):
    """把目录树打成 initramfs 可用的 newc cpio。"""
    ino = 0
    with open(out_path, "wb") as f:
        def emit(name, path):
            nonlocal ino
            st = path.stat()
            if path.is_dir():
                mode, data = 0o040755, b""
            else:
                executable = bool(st.st_mode & 0o111) or path.name in _EXEC_NAMES
                mode = 0o100755 if executable else 0o100644
                data = path.read_bytes()
            f.write(_newc_entry(name, mode, data, ino, st.st_mtime))
            ino += 1

        emit(".", root)
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames.sort()
            filenames.sort()
            base = Path(dirpath)
            rel = base.relative_to(root)
            prefix = "" if str(rel) == "." else rel.as_posix() + "/"
            for d in dirnames:
                emit(prefix + d, base / d)
            for name in filenames:
                emit(prefix + name, base / name)
        f.write(_newc_entry("TRAILER!!!", 0, b"", 0, 0))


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
    _write_newc(root, out)
    return out


def install_5p(d, bootweb_img):
    """在 5 分区 OpenWrt 上通过 kexec 写入 bootweb + env。"""
    for p in (IMAGE_DIAG, KEXEC, ROOT_TEMPLATE, bootweb_img):
        if not Path(p).exists():
            raise RuntimeError(f"缺少 kexec 安装文件: {p}")

    blob, pairs, endian = read_env_block(d.t)
    bak = BACK / f"env.orig.{time.strftime('%Y%m%d-%H%M%S')}.bin"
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
