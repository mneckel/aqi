# -*- coding: utf-8 -*-
"""
Script Name: aqi.py
Description: Display AQI, temp, Humidity
Author: Matt Eckelman
Created: 2026-12-02
Version: 1.1
Usage: python3 on Raspberry Pi Pico
"""


import time
from machine import I2C, Pin
from sh1106 import SH1106_I2C
from bme680 import BME680_I2C

# --- Hardware Setup (Raspberry Pi Pico 2, I2C0 on GP4/GP5) ---
WIDTH = 128
HEIGHT = 64

i2c = I2C(0, sda=Pin(4), scl=Pin(5), freq=100_000)

# Auto-detect BME680 address (0x77 default, 0x76 when SDO/ADDR is tied to GND)
devices = i2c.scan()
if 0x77 in devices:
    bme_addr = 0x77
elif 0x76 in devices:
    bme_addr = 0x76
else:
    raise RuntimeError("BME680 not found on I2C bus. Check wiring.")

oled_addr = 0x3C if 0x3C in devices else 0x3D

oled = SH1106_I2C(WIDTH, HEIGHT, i2c, addr=oled_addr)
bme = BME680_I2C(i2c=i2c, address=bme_addr)

# --- Air Quality Estimation Parameters ---
# Gas resistance rises in cleaner air and drops when VOCs are present.
# We track a slow baseline (gas_baseline) and compensate for relative humidity.
HUM_TARGET = 40.0       # Ideal indoor relative humidity (%)
GAS_WEIGHT = 0.75       # 75% VOC gas score, 25% humidity balance
BASELINE_ALPHA = 0.01   # Slow adaptation rate toward cleaner air readings

gas_baseline = None
warmup_samples = 0
WARMUP_TARGET = 15      # ~30 seconds at 2s sample interval


def compute_aqi_score(temp_c, hum_rh, gas_ohms):
    global gas_baseline, warmup_samples

    # Humidity compensation factor (~0.25% gas resistance change per %RH)
    hum_offset = hum_rh - HUM_TARGET
    hum_factor = max(0.2, 1.0 - (hum_offset * 0.0025))
    comp_gas = gas_ohms * hum_factor

    if gas_baseline is None:
        gas_baseline = comp_gas
    else:
        # Update baseline slowly when compensated gas is higher than or near baseline
        if comp_gas >= gas_baseline:
            gas_baseline += BASELINE_ALPHA * (comp_gas - gas_baseline)
        else:
            gas_baseline += (BASELINE_ALPHA * 0.1) * (comp_gas - gas_baseline)

    warmup_samples += 1

    # Ratio > 1.0 means cleaner than baseline; < 1.0 means higher VOCs
    ratio = comp_gas / max(gas_baseline, 1.0)
    gas_score = max(0.0, min(100.0, ratio * 100.0))

    # Humidity comfort score (100% at HUM_TARGET, tapering smoothly away)
    hum_score = max(0.0, min(100.0, 100.0 - abs(hum_rh - HUM_TARGET) * 1.5))

    aqi_0_to_100 = int(round(GAS_WEIGHT * gas_score + (1.0 - GAS_WEIGHT) * hum_score))
    aqi_0_to_100 = max(0, min(100, aqi_0_to_100))

    if warmup_samples < WARMUP_TARGET:
        label = "CAL"
    elif aqi_0_to_100 >= 80:
        label = "GOOD"
    elif aqi_0_to_100 >= 60:
        label = "FAIR"
    elif aqi_0_to_100 >= 40:
        label = "MOD"
    else:
        label = "POOR"

    return aqi_0_to_100, label, comp_gas


def render_display(aqi_score, label, temp_c, hum_rh, press_hpa, gas_kohms):
    oled.fill(0)

    # Top header & AQI readout
    oled.text("AIR QUALITY", 0, 0)
    oled.text(label, 96, 0)
    oled.text("AQI: {:3d}/100".format(aqi_score), 0, 12)

    # Progress bar (x=0..127, y=23..29)
    bar_w = WIDTH - 2
    fill_w = int((aqi_score / 100.0) * (bar_w - 2))
    oled.rect(0, 23, bar_w, 7, 1)
    if fill_w > 0:
        oled.fill_rect(1, 24, fill_w, 5, 1)

    # Divider & environmental telemetry
    oled.hline(0, 33, WIDTH, 1)
    oled.text("T:{:5.1f}C  H:{:3.0f}%".format(temp_c, hum_rh), 0, 37)
    oled.text("  {:5.1f}F".format((temp_c * 9/5)+32), 0, 47)
    oled.text("Gas:{:6.1f} kOhm".format(gas_kohms), 0, 56)

    oled.show()


# --- Main Loop ---
while True:
    try:
        temp_c = bme.temperature - 3.4          # Offset calibration
        hum_rh = bme.humidity
        press_hpa = bme.pressure
        gas_ohms = bme.gas

        aqi_score, label, _ = compute_aqi_score(temp_c, hum_rh, gas_ohms)
        render_display(
            aqi_score=aqi_score,
            label=label,
            temp_c=temp_c,
            hum_rh=hum_rh,
            press_hpa=press_hpa,
            gas_kohms=gas_ohms / 1000.0,
        )
    except OSError as err:
        oled.fill(0)
        oled.text("I2C READ ERROR", 0, 16)
        oled.text(str(err)[:21], 0, 32)
        oled.show()

    time.sleep(2)