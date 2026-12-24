/* SPDX-License-Identifier: GPL-2.0 */
#include "hw.h"

static uint32_t g_bootm_magic_once = 0x4f4e4345U; /* in .data, reloaded once per bootm */

int bootweb_main(int argc, char *const argv[])
{
	uint8_t nand_id[4];
	uint8_t mac[6];
	char sn[32];
	struct zxbw_state st;
	int enter_web = 0;
	int env_upgraded = 0;
	int ram_force_web = (mmio_r32(FORCE_WEB_MAGIC_ADDR) == FORCE_WEB_MAGIC);

	(void)argc;
	(void)argv;

	/* U-Boot bootm may call standalone ep twice on some versions */
	if (g_bootm_magic_once != 0x4f4e4345U)
		return 0;
	g_bootm_magic_once = 0U;

	timer_init();

	if (nand_init(nand_id) != 0) {
		bprintf("[BootWeb] SPI-NAND init failed!\n");
		return -1;
	}

	gpio_init();

	bprintf("\n[BootWeb] %s BootWeb %s (NAND ID=%02x %02x %02x)\n",
		hw_get_model_name(), BOOTWEB_VERSION, nand_id[0], nand_id[1], nand_id[2]);

	if (!ram_force_web && uboot_env_ensure_order() > 0)
		env_upgraded = 1;

	zxbw_load_state(&st);
	zxbw_get_identity(mac, sn);

	if (ram_force_web) {
		mmio_w32(FORCE_WEB_MAGIC_ADDR, 0U);
		dcache_clean_range((void *)FORCE_WEB_MAGIC_ADDR, 64U);
		bprintf("[BootWeb] RAM magic detected -> entering Web recovery\n");
		enter_web = 1;
	} else if (st.mode == ZXBW_MODE_BOOTWEB) {
		bprintf("[BootWeb] One-shot BootWeb flag detected -> resetting to OWRT\n");
		st.mode = ZXBW_MODE_OWRT;
		zxbw_save_state(&st);
		enter_web = 1;
	} else {
		/* 3000ms continuous-hold WPS / WLAN / Reset button window.
		 * G7615AV5 WPS = GPIO 47 (gpio2.15, active-low), also aliased as
		 * GPIO_BTN_LED. Gate logic is adapted from traceless/zte133-flash
		 * bootweb/src/entry_gate.c (fail-closed + continuous hold, no 50ms
		 * accidental debounce):
		 *   hold WPS on reboot -> http://192.168.1.1/ Web recovery
		 *   release before 3s    -> normal boot (OWRT / OEM fallback)
		 */
		int btn;
#if defined(SOC_ZX279133)
		uint32_t wps_pin = hw_is_g7611v2() ? GPIO_G7611V2_BTN_WPS : GPIO_BTN_WPS;
#else
		uint32_t wps_pin = GPIO_BTN_WPS;
#endif
		bprintf("[BootWeb] Hold WPS (GPIO %u) for %u ms to enter Web recovery...\n",
			(unsigned)wps_pin, (unsigned)BOOTWEB_WPS_HOLD_MS);
		btn = bw_wps_hold_entry(BOOTWEB_WPS_HOLD_MS);
		if (btn > 0) {
			bprintf("[BootWeb] Button GPIO %d held %u ms -> entering Web recovery\n",
				btn, (unsigned)BOOTWEB_WPS_HOLD_MS);
			enter_web = 1;
		} else if (btn < 0) {
			bprintf("[BootWeb] WPS GPIO verification failed -> button entry disabled (fail-closed)\n");
		}
		if (enter_web && st.mode != ZXBW_MODE_OWRT) {
			st.mode = ZXBW_MODE_OWRT;
			zxbw_save_state(&st);
		}
	}

	if (enter_web) {
		bootweb_server_run(mac, sn);
		return 0;
	}

	/* Ensure FIT buffer starts invalid unless loaded */
	mmio_w32(FIT_LOAD_ADDR, 0U);
	dcache_clean_range((void *)FIT_LOAD_ADDR, 64U);

	if (st.mode == ZXBW_MODE_OEM_ONCE) {
		if (env_upgraded) {
			bprintf("[BootWeb] U-Boot env upgraded -> rebooting once for OEM boot\n");
			soc_reset();
		}
		bprintf("[BootWeb] One-shot OEM boot flag detected -> clearing to OWRT and booting OEM\n");
		st.mode = ZXBW_MODE_OWRT;
		zxbw_save_state(&st);
		return 0;
	}

	{
		uint32_t fit_sz = 0;
		uint64_t t_start = get_time_ms();
		if (mtd8_load_fit_to_ram(FIT_LOAD_ADDR, &fit_sz) == 0) {
			bprintf("[BootWeb] Loaded OpenWrt FIT (%u bytes) to 0x%08x in %u ms\n",
				fit_sz, (unsigned)FIT_LOAD_ADDR,
				(unsigned)(get_time_ms() - t_start));
			led_set(GPIO_LED_POWER, 1);
			led_set(GPIO_LED_PON, 1);
		} else if (oem_k1_is_valid()) {
			mmio_w32(FIT_LOAD_ADDR, 0U);
			dcache_clean_range((void *)FIT_LOAD_ADDR, 64U);
			if (env_upgraded) {
				bprintf("[BootWeb] U-Boot env upgraded -> rebooting once for OEM boot\n");
				soc_reset();
			}
			bprintf("[BootWeb] No OpenWrt firmware & OEM kernel1 valid -> booting OEM\n");
			return 0;
		} else {
			bprintf("[BootWeb] No valid OpenWrt firmware -> entering Web recovery\n");
			mmio_w32(FIT_LOAD_ADDR, 0U);
			dcache_clean_range((void *)FIT_LOAD_ADDR, 64U);
			bootweb_server_run(mac, sn);
			return 0;
		}
	}

	return 0;
}
