.PHONY: all bootweb flasher dist clean

UNAME_S := $(shell uname -s)

all: bootweb flasher

bootweb:
	$(MAKE) -C bootweb all

flasher: bootweb
ifeq ($(UNAME_S),Darwin)
	$(MAKE) -C macos-flasher all
ifneq ($(shell command -v x86_64-w64-mingw32-gcc 2>/dev/null),)
	$(MAKE) -C windows-flasher all
endif
else
	$(MAKE) -C windows-flasher all
endif

dist: bootweb
	mkdir -p dist
	cp bootweb/bootweb.uImage dist/bootweb.uImage
	cp bootweb/bootweb-g7615.uImage dist/bootweb-g7615.uImage
	cp bootweb/bootweb-133.uImage dist/bootweb-133.uImage
	cp bootweb/ctl/zx_bootweb_ctl dist/zx_bootweb_ctl
	cp bootweb/ctl/zx_bootweb_ctl_ponwrt dist/zx_bootweb_ctl_ponwrt
ifeq ($(UNAME_S),Darwin)
	$(MAKE) -C macos-flasher dist OUT_DIR="$(abspath dist)"
ifneq ($(shell command -v x86_64-w64-mingw32-gcc 2>/dev/null),)
	$(MAKE) -C windows-flasher dist OUT_DIR="$(abspath dist)"
endif
else
	$(MAKE) -C windows-flasher dist OUT_DIR="$(abspath dist)"
endif

clean:
	$(MAKE) -C bootweb clean
	$(MAKE) -C windows-flasher clean
	$(MAKE) -C macos-flasher clean
	rm -rf dist
