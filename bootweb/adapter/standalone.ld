/* Development-only placement. Not a vendor BTL container or flash payload.
 * 0x98000000 lies in the measured free window 0x93000000-0x9D6F9000; see
 * docs/spec-bootweb-ram-20261103/ram-map.md. */
ENTRY(bootweb_standalone)
EXTERN(bw_lwip_bind)
SECTIONS {
    . = 0x98000000;
    .text : { KEEP(*(.text.entry)) *(.text .text.*) }
    .rodata : { *(.rodata .rodata.*) }
    .data : { *(.data .data.*) }
    . = ALIGN(16);
    __bss_start = .;
    .bss (NOLOAD) : { *(.bss .bss.*) *(COMMON) }
    __bss_end = .;
    /DISCARD/ : { *(.comment) *(.eh_frame*) }
}
