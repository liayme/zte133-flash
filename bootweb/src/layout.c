/* SPDX-License-Identifier: GPL-2.0-only */
#include "internal.h"
/* One table today. New models append an enum value (bootweb.h), a matching
 * entry here, an FDT validator and their own adapter constants.
 *
 * BW_LAYOUT_F7005:
 *   u-boot 3M@0x0 (env at 0x280000), others 2M@0x300000 (stock BootImageNum;
 *   bootweb lives in its last 256 KiB at 0x4C0000), parameter tags 2M@0x500000
 *   (stock optical-port data, never written), kernel 16M@0x700000,
 *   ubi 233M@0x1700000. This matches the third-party 5-partition table.
 * No factory partition: reset runs in userspace, so factory_size 0 makes the
 * service advertise can_factory_restore=false and the page hide those forms.
 * Secure boot validates 0x0..0x280000, so the fingerprint window is the first
 * read-only erase block and nothing may be written below the kernel. */
static const char *const f7005_devices[] = {"zte,f7005mv3", 0};
static const struct bw_layout_info table[BW_LAYOUT_COUNT] = {
    {BW_LAYOUT_F7005, 0x0u, 0x20000u, BW_BASE_F7005,
     0u, 0x700000u, 0x1700000u, 0xe900000u, 0, 0,
     BW_BOARD_F7005, "F7005MV3", BW_FDT_F7005, "rootfs.ubi",
     f7005_devices},
};
const struct bw_layout_info *bw_layout_info(uint32_t layout) {
    return layout < BW_LAYOUT_COUNT ? &table[layout] : 0;
}
const char *bw_layout_base(uint32_t layout) {
    return layout < BW_LAYOUT_COUNT ? table[layout].base_sha256 : 0;
}
/* One F7005 image covers the two U-Boot builds seen in the field. The compiled
 * BW_BASE_F7005 is included as well so test builds and future per-board builds
 * keep working without a second table. */
static const char *const f7005_known_bases[] = {
    BW_BASE_F7005_N19, BW_BASE_F7005_N22, BW_BASE_F7005, 0
};
int bw_base_known(uint32_t layout, const char *base) {
    unsigned i;
    if (!base || !bw_hex64(base)) return 0;
    if (layout == BW_LAYOUT_F7005) {
        for (i = 0; f7005_known_bases[i]; i++)
            if (f7005_known_bases[i][0] && bw_string(base, f7005_known_bases[i]))
                return 1;
        return 0;
    }
    {
        const struct bw_layout_info *li = bw_layout_info(layout);
        return li && li->base_sha256[0] && bw_string(base, li->base_sha256);
    }
}
