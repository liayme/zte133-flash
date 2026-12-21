/* SPDX-License-Identifier: GPL-2.0-only
 * In-place bootweb self-update. The running image executes from RAM, so its
 * own NAND slot can be erased and rewritten without stopping the service.
 * A bootable image must be contiguous: unlike firmware spans, a failed erase
 * or a bad block in the slot aborts before anything is erased. */
#include "internal.h"

#define SELF_HEAD 64u

static uint32_t be32(const uint8_t *p) {
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
           ((uint32_t)p[2] << 8) | p[3];
}

static int slot_ok(const struct bw_self_port *p, char *error) {
    if (!p || !p->size || !p->is_bad || !p->read || !p->erase || !p->write_page)
        return bw_fail(error, "bootweb self-update is not available on this build");
    if ((p->offset & (BW_ERASE_SIZE - 1u)) || (p->size & (BW_ERASE_SIZE - 1u)))
        return bw_fail(error, "invalid bootweb slot geometry");
    return 0;
}

int bw_self_check(const struct bw_self_port *p, const void *image, size_t n,
                  const char *prefix, char name[33], char error[BW_ERROR_SIZE]) {
    const uint8_t *img = image;
    uint8_t head[64];
    size_t i, len = 0;

    if (slot_ok(p, error)) return -1;
    if (!img || n < SELF_HEAD + 1u || n > p->size)
        return bw_fail(error, "bootweb image exceeds its 256 KiB slot");
    if (be32(img) != 0x27051956u)
        return bw_fail(error, "not a legacy uImage");
    if (be32(img + 12) != n - SELF_HEAD)
        return bw_fail(error, "truncated or padded uImage payload");
    /* Load/entry 0x93000000, OS=U-Boot, ARM64, standalone, uncompressed. */
    if (be32(img + 16) != 0x93000000u || be32(img + 20) != 0x93000000u ||
        img[28] != 0x11u || img[29] != 0x16u || img[30] != 0x01u || img[31] != 0x00u)
        return bw_fail(error, "uImage is not a bootweb standalone image");
    bw_copy(head, img, SELF_HEAD);
    bw_zero(head + 4, 4);
    if (bw_crc32(head, SELF_HEAD) != be32(img + 4))
        return bw_fail(error, "uImage header CRC mismatch");
    if (bw_crc32(img + SELF_HEAD, n - SELF_HEAD) != be32(img + 24))
        return bw_fail(error, "uImage data CRC mismatch");
    while (len < 32u && img[32u + len]) len++;
    if (len >= 32u || !prefix || !prefix[0])
        return bw_fail(error, "uImage has no bootweb name");
    for (i = 0; prefix[i]; i++)
        if (i >= len || img[32u + i] != (uint8_t)prefix[i])
            return bw_fail(error, "uImage belongs to another board");
    if (name) {
        bw_zero(name, 33);
        bw_copy(name, img + 32, len);
    }
    return 0;
}

int bw_self_apply(const struct bw_self_port *p, const void *image, size_t n,
                  void *scratch, size_t scratch_bytes, char error[BW_ERROR_SIZE]) {
    const uint8_t *img = image;
    uint8_t *buf = scratch;
    uint32_t blocks, i;
    size_t at, chunk;

    if (slot_ok(p, error)) return -1;
    if (!img || !n || n > p->size || !buf || scratch_bytes < BW_PAGE_SIZE)
        return bw_fail(error, "bootweb self-update buffer is too small");

    /* Check every block before the first erase: a skipped block would break
     * the image layout that U-Boot loads contiguously. */
    blocks = p->size / BW_ERASE_SIZE;
    for (i = 0; i < blocks; i++) {
        int b = p->is_bad(p->context, p->offset + i * BW_ERASE_SIZE);
        if (b < 0) return bw_fail(error, "bad-block query failed for the bootweb slot");
        if (b) return bw_fail(error, "bootweb slot contains a bad block; use the PC script");
    }
    for (i = 0; i < blocks; i++) {
        if (p->poll) p->poll(p->context);
        if (p->erase(p->context, p->offset + i * BW_ERASE_SIZE))
            return bw_fail(error, "NAND erase failed in the bootweb slot; old image is gone");
    }
    for (at = 0; at < n; at += BW_PAGE_SIZE) {
        chunk = n - at;
        if (chunk > BW_PAGE_SIZE) chunk = BW_PAGE_SIZE;
        bw_copy(buf, img + at, chunk);
        while (chunk < BW_PAGE_SIZE) buf[chunk++] = 0xff;
        if (p->poll) p->poll(p->context);
        if (p->write_page(p->context, p->offset + (uint32_t)at, buf))
            return bw_fail(error, "NAND write failed in the bootweb slot; reinstall with the PC script");
    }
    for (at = 0; at < n; ) {
        chunk = n - at;
        if (chunk > scratch_bytes) chunk = scratch_bytes;
        if (p->poll) p->poll(p->context);
        if (p->read(p->context, p->offset + (uint32_t)at, buf, chunk))
            return bw_fail(error, "readback failed in the bootweb slot");
        if (!bw_equal(buf, img + at, chunk))
            return bw_fail(error, "bootweb readback mismatch; reinstall with the PC script");
        at += chunk;
    }
    return 0;
}
