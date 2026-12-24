/* SPDX-License-Identifier: GPL-2.0-only
 * G7615AV5 WPS button entry gate.
 *
 * Adapted from traceless/zte133-flash/bootweb/src/entry_gate.c:
 *   - fail-closed GPIO verification before any button is trusted
 *   - continuous hold (>= 3000 ms) instead of a short debounce, so a brief
 *     accidental press never drops ZWRT into the recovery console
 *   - LED heartbeat feedback while the button is held
 *
 * G7615AV5 (ZX279133) button map, from hw.h / gpio_init():
 *   WPS   = GPIO 47 / gpio2.15 (active-low) == GPIO_BTN_LED
 *   WLAN  = GPIO 48 / gpio3.0  (active-low)
 *   Reset = GPIO 25 / gpio1.9  (active-low)
 * G7611V2 (ZX279133) uses GPIO 0 / 30 / 25 respectively.
 *
 * This file is compiled into bootweb-133.* only (see bootweb/Makefile).
 */
#include "hw.h"

struct bw_entry_io {
	void *context;
	int (*gpio_verified)(void *context);
	int (*pressed)(void *context);
	uint64_t (*milliseconds)(void *context);
	void (*poll)(void *context);
	void (*led)(void *context, int on);
	uint32_t hold_ms;
};

/* Candidate buttons in priority order; WPS is always first. */
static uint32_t g_entry_gpios[3];
static uint32_t g_entry_count;
static uint32_t g_entry_active_gpio;
static uint32_t g_entry_led_state;

static void bw_entry_load_candidates(void)
{
	g_entry_count = 0U;
	g_entry_active_gpio = 0U;
#if defined(SOC_ZX279133)
	if (hw_is_g7611v2()) {
		g_entry_gpios[g_entry_count++] = GPIO_G7611V2_BTN_WPS;
		g_entry_gpios[g_entry_count++] = GPIO_G7611V2_BTN_WLAN;
		g_entry_gpios[g_entry_count++] = GPIO_G7611V2_BTN_RESET;
		return;
	}
#endif
	g_entry_gpios[g_entry_count++] = GPIO_BTN_WPS;
	g_entry_gpios[g_entry_count++] = GPIO_BTN_WLAN;
	g_entry_gpios[g_entry_count++] = GPIO_BTN_RESET;
}

/* Fail-closed: the GPIO bank must be readable and give stable 0/1 samples. */
static int bw_entry_gpio_verified(void *context)
{
	uint32_t i;
	int first, second;
	(void)context;

	if (g_entry_count == 0U)
		return 0;
	for (i = 0U; i < g_entry_count; i++) {
		if (g_entry_gpios[i] > 127U)
			return 0;
		first = gpio_get(g_entry_gpios[i]);
		second = gpio_get(g_entry_gpios[i]);
		if (first < 0 || first > 1 || second < 0 || second > 1 || first != second)
			return 0;
	}
	return 1;
}

/* Buttons are active-low; returns 1 when any candidate is held down. */
static int bw_entry_pressed(void *context)
{
	uint32_t i;
	int v;
	(void)context;

	g_entry_active_gpio = 0U;
	for (i = 0U; i < g_entry_count; i++) {
		v = gpio_get(g_entry_gpios[i]);
		if (v < 0 || v > 1)
			return -1;
		if (v == 0) {
			g_entry_active_gpio = g_entry_gpios[i];
			return 1;
		}
	}
	return 0;
}

static uint64_t bw_entry_milliseconds(void *context)
{
	(void)context;
	return get_time_ms();
}

static void bw_entry_poll(void *context)
{
	(void)context;
	/* 10 ms poll cadence matches the original main.c loop. */
	mdelay(10);
}

static void bw_entry_led(void *context, int on)
{
	(void)context;
	if ((uint32_t)on != g_entry_led_state) {
		g_entry_led_state = (uint32_t)on;
		led_set(GPIO_LED_FAULT, on);
	}
}

/* Continuous-hold gate (traceless/zte133-flash entry_gate.c semantics). */
static int bw_entry_gate(const struct bw_entry_io *p)
{
	uint64_t start, now;
	int pressed;

	if (!p || !p->gpio_verified || !p->pressed || !p->milliseconds ||
	    !p->poll || !p->led || p->hold_ms == 0U)
		return -1;
	if (p->gpio_verified(p->context) != 1)
		return -1;
	pressed = p->pressed(p->context);
	if (pressed < 0 || pressed > 1)
		return -1;
	if (!pressed)
		return 0;

	start = p->milliseconds(p->context);
	g_entry_led_state = 2U; /* force first LED update */
	for (;;) {
		p->poll(p->context);
		pressed = p->pressed(p->context);
		if (pressed < 0 || pressed > 1) {
			p->led(p->context, 0);
			return -1;
		}
		if (!pressed) {
			p->led(p->context, 0);
			return 0;
		}
		now = p->milliseconds(p->context);
		if (now >= start && (now - start) >= (uint64_t)p->hold_ms) {
			p->led(p->context, 0);
			return 1;
		}
		p->led(p->context, (int)(((now - start) / 250U) & 1U));
	}
}

/* Returns the pressed GPIO number on success, 0 when no button was held,
 * -1 when GPIO verification failed (fail-closed: caller skips button entry). */
int bw_wps_hold_entry(uint32_t hold_ms)
{
	struct bw_entry_io io;
	int rc;

	bw_entry_load_candidates();
	io.context = 0;
	io.gpio_verified = bw_entry_gpio_verified;
	io.pressed = bw_entry_pressed;
	io.milliseconds = bw_entry_milliseconds;
	io.poll = bw_entry_poll;
	io.led = bw_entry_led;
	io.hold_ms = hold_ms ? hold_ms : BOOTWEB_WPS_HOLD_MS;

	rc = bw_entry_gate(&io);
	if (rc < 0)
		return -1;
	if (rc == 0)
		return 0;
	return (int)g_entry_active_gpio;
}
