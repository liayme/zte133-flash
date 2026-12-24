ifeq ($(shell command -v aarch64-linux-gnu-gcc 2>/dev/null),)
OPENWRT_STAGING ?= $(firstword $(wildcard /home/wen/WorkBuddy/openwrt/staging_dir /home/wen/WorkBuddy/openwrt1/openwrt/staging_dir /home/wen/WorkBuddy/openwrt1/immortalwrt-wen/staging_dir))
export STAGING_DIR ?= $(OPENWRT_STAGING)
CROSS_COMPILE ?= $(dir $(firstword $(wildcard $(OPENWRT_STAGING)/toolchain-*/bin/aarch64-openwrt-linux-musl-gcc)))aarch64-openwrt-linux-musl-
else
CROSS_COMPILE ?= aarch64-linux-gnu-
endif
ifeq ($(origin CC),default)
CC := $(CROSS_COMPILE)gcc
endif
OBJCOPY := $(CROSS_COMPILE)objcopy
LINUX_CC ?= $(CC)

CFLAGS := -Os -ffreestanding -fno-builtin -fno-stack-protector -fno-pic -fno-pie \
	-fno-tree-loop-distribute-patterns \
	-mstrict-align -mgeneral-regs-only -ffixed-x18 -Wall -Wextra -Werror
LDFLAGS := -nostdlib -static -Wl,--no-warn-rwx-segments -T bootweb.ld

SRCS_C := hw.c entry_wps.c ubi_flash.c eth_httpd.c main.c
OBJS := start.o $(SRCS_C:.c=.o)
OBJS_G7615 := start.g7615.o $(SRCS_C:.c=.g7615.o)
OBJS_133 := start.133.o $(SRCS_C:.c=.133.o)

all: bootweb.uImage bootweb-g7615.uImage bootweb-133.uImage bootweb-g7615av5.uImage ctl/zx_bootweb_ctl ctl/zx_bootweb_ctl_ponwrt

%.o: %.c hw.h webui.h
	$(CC) $(CFLAGS) -c $< -o $@

start.o: start.S
	$(CC) $(CFLAGS) -c $< -o $@

%.g7615.o: %.c hw.h webui.h eth_zx279132_hw.h
	$(CC) $(CFLAGS) -DSOC_ZX279132 -c $< -o $@

start.g7615.o: start.S
	$(CC) $(CFLAGS) -c $< -o $@

%.133.o: %.c hw.h webui.h eth_zx279133_hw.h
	$(CC) $(CFLAGS) -DSOC_ZX279133 -c $< -o $@

start.133.o: start.S
	$(CC) $(CFLAGS) -c $< -o $@

bootweb.elf: $(OBJS) bootweb.ld
	$(CC) $(CFLAGS) $(OBJS) $(LDFLAGS) -o $@

bootweb.bin: bootweb.elf
	$(OBJCOPY) -O binary $< $@

bootweb.uImage: bootweb.bin mkimage_standalone.py
	python3 mkimage_standalone.py bootweb.bin $@ 0x8f000000 "F7610U BootWeb"

bootweb-g7615.elf: $(OBJS_G7615) bootweb.ld
	$(CC) $(CFLAGS) $(OBJS_G7615) $(LDFLAGS) -o $@

bootweb-g7615.bin: bootweb-g7615.elf
	$(OBJCOPY) -O binary $< $@

bootweb-g7615.uImage: bootweb-g7615.bin mkimage_standalone.py
	python3 mkimage_standalone.py bootweb-g7615.bin $@ 0x8f000000 "G7615 BootWeb"

bootweb-133.elf: $(OBJS_133) bootweb.ld
	$(CC) $(CFLAGS) $(OBJS_133) $(LDFLAGS) -o $@

bootweb-133.bin: bootweb-133.elf
	$(OBJCOPY) -O binary $< $@

bootweb-133.uImage: bootweb-133.bin mkimage_standalone.py
	python3 mkimage_standalone.py bootweb-133.bin $@ 0x8f000000 "ZX133 BootWeb"

# G7615AV5 (ZX279133) 专用文件名；uImage 内标识必须与 hw.h:BOOTWEB_IH_NAME、
# zx_bootweb_ctl.c:cfg->ih_name 完全一致（"ZX133 BootWeb"），否则
# zx_bootweb_ctl install 与 BootWeb 网页原地升级都会拒绝该镜像。
bootweb-g7615av5.uImage: bootweb-133.bin mkimage_standalone.py
	python3 mkimage_standalone.py bootweb-133.bin $@ 0x8f000000 "ZX133 BootWeb"

ctl/zx_bootweb_ctl: ctl/zx_bootweb_ctl.c
	$(LINUX_CC) -Os -s -static -Wall -Wextra -Werror $< -o $@

ctl/zx_bootweb_ctl_ponwrt: ctl/zx_bootweb_ctl.c
	$(LINUX_CC) -DPONWRT_FIRMWARE -Os -s -static -Wall -Wextra -Werror $< -o $@

clean:
	rm -f *.o *.elf *.bin bootweb.uImage bootweb-g7615.uImage bootweb-133.uImage bootweb-g7615av5.uImage ctl/zx_bootweb_ctl ctl/zx_bootweb_ctl_ponwrt

.PHONY: all clean
