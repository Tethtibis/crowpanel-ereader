#include "power_bus.h"
#include "pins.h"
#include <SPI.h>
#include <SD.h>
#include <esp_sleep.h>
#include <driver/rtc_io.h>

static SPIClass s_sd_spi(HSPI);
static bool s_sd_mounted = false;
static uint32_t s_last_btn_ms = 0;

void power_init() {
    pinMode(PIN_PWR_LED, OUTPUT);
    digitalWrite(PIN_PWR_LED, LOW);

    pinMode(PIN_EPD_PWR, OUTPUT);
    digitalWrite(PIN_EPD_PWR, LOW);

    pinMode(PIN_SD_PWR, OUTPUT);
    digitalWrite(PIN_SD_PWR, LOW);

    pinMode(PIN_KEY_EXIT, INPUT_PULLUP);
    pinMode(PIN_KEY_HOME, INPUT_PULLUP);
    pinMode(PIN_KEY_NEXT, INPUT_PULLUP);
    pinMode(PIN_KEY_OK,   INPUT_PULLUP);
    pinMode(PIN_KEY_PRV,  INPUT_PULLUP);
}

void power_epd_on() {
    pinMode(PIN_EPD_PWR, OUTPUT);
    digitalWrite(PIN_EPD_PWR, HIGH);
    delay(15);
}

void power_epd_off() {
    digitalWrite(PIN_EPD_PWR, LOW);
    // Isolate EPD SPI & control pins to prevent back-powering through ESD diodes
    pinMode(PIN_EPD_SCK,  INPUT);
    pinMode(PIN_EPD_MOSI, INPUT);
    pinMode(PIN_EPD_CS,   INPUT);
    pinMode(PIN_EPD_DC,   INPUT);
    pinMode(PIN_EPD_RES,  INPUT);
    pinMode(PIN_EPD_BUSY, INPUT);
}

bool power_sd_mount() {
    if (s_sd_mounted) return true;
    pinMode(PIN_SD_PWR, OUTPUT);
    digitalWrite(PIN_SD_PWR, HIGH);
    delay(20);
    s_sd_spi.begin(PIN_SD_SCK, PIN_SD_MISO, PIN_SD_MOSI, PIN_SD_CS);
    if (!SD.begin(PIN_SD_CS, s_sd_spi, 20000000)) {
        s_sd_spi.end();
        digitalWrite(PIN_SD_PWR, LOW);
        return false;
    }
    s_sd_mounted = true;
    return true;
}

void power_sd_unmount() {
    if (s_sd_mounted) {
        SD.end();
        s_sd_spi.end();
        s_sd_mounted = false;
    }
    pinMode(PIN_SD_PWR, OUTPUT);
    digitalWrite(PIN_SD_PWR, LOW);
    // Isolate SD SPI pins to avoid quiescent leakage
    pinMode(PIN_SD_SCK,  INPUT);
    pinMode(PIN_SD_MISO, INPUT);
    pinMode(PIN_SD_MOSI, INPUT);
    pinMode(PIN_SD_CS,   INPUT);
}

ButtonEvent power_get_wake_button() {
    esp_sleep_wakeup_cause_t cause = esp_sleep_get_wakeup_cause();
    if (cause == ESP_SLEEP_WAKEUP_EXT1) {
        uint64_t status = esp_sleep_get_ext1_wakeup_status();
        if (status & (1ULL << PIN_KEY_NEXT)) return BTN_NEXT;
        if (status & (1ULL << PIN_KEY_PRV))  return BTN_PRV;
        if (status & (1ULL << PIN_KEY_HOME)) return BTN_HOME;
        if (status & (1ULL << PIN_KEY_OK))   return BTN_OK;
        if (status & (1ULL << PIN_KEY_EXIT)) return BTN_EXIT;
    } else if (cause == ESP_SLEEP_WAKEUP_EXT0) {
        return BTN_NEXT;
    }
    // Check live pin state in case button is still held right after wake
    if (digitalRead(PIN_KEY_NEXT) == LOW) return BTN_NEXT;
    if (digitalRead(PIN_KEY_PRV)  == LOW) return BTN_PRV;
    if (digitalRead(PIN_KEY_HOME) == LOW) return BTN_HOME;
    if (digitalRead(PIN_KEY_OK)   == LOW) return BTN_OK;
    if (digitalRead(PIN_KEY_EXIT) == LOW) return BTN_EXIT;
    return BTN_NONE;
}

static bool wait_release(int pin) {
    uint32_t t0 = millis();
    while (digitalRead(pin) == LOW && (millis() - t0) < 600) {
        delay(5);
    }
    return true;
}

ButtonEvent power_poll_button() {
    uint32_t now = millis();
    if (now - s_last_btn_ms < 140) return BTN_NONE;

    const struct { int pin; ButtonEvent ev; } map[] = {
        { PIN_KEY_NEXT, BTN_NEXT },
        { PIN_KEY_PRV,  BTN_PRV  },
        { PIN_KEY_OK,   BTN_OK   },
        { PIN_KEY_HOME, BTN_HOME },
        { PIN_KEY_EXIT, BTN_EXIT },
    };

    for (auto &m : map) {
        if (digitalRead(m.pin) == LOW) {
            delay(25);
            if (digitalRead(m.pin) == LOW) {
                wait_release(m.pin);
                s_last_btn_ms = millis();
                return m.ev;
            }
        }
    }
    return BTN_NONE;
}

void power_enter_deep_sleep() {
    power_sd_unmount();
    power_epd_off();
    digitalWrite(PIN_PWR_LED, LOW);

    // Ensure all 5 control buttons are released before arming wakeups
    uint32_t t0 = millis();
    while ((millis() - t0) < 800) {
        if (digitalRead(PIN_KEY_EXIT) == HIGH &&
            digitalRead(PIN_KEY_HOME) == HIGH &&
            digitalRead(PIN_KEY_NEXT) == HIGH &&
            digitalRead(PIN_KEY_OK)   == HIGH &&
            digitalRead(PIN_KEY_PRV)  == HIGH) {
            break;
        }
        delay(10);
    }

    const gpio_num_t wake_pins[] = {
        (gpio_num_t)PIN_KEY_EXIT,
        (gpio_num_t)PIN_KEY_HOME,
        (gpio_num_t)PIN_KEY_NEXT,
        (gpio_num_t)PIN_KEY_OK,
        (gpio_num_t)PIN_KEY_PRV,
    };
    uint64_t mask = 0;
    for (auto p : wake_pins) {
        rtc_gpio_pullup_en(p);
        rtc_gpio_pulldown_dis(p);
        mask |= (1ULL << (uint64_t)p);
    }

#ifdef ESP_EXT1_WAKEUP_ANY_LOW
    esp_sleep_enable_ext1_wakeup(mask, ESP_EXT1_WAKEUP_ANY_LOW);
#else
    // IDF 4.4 fallback: EXT0 on NEXT (page turn) + EXT1 on HOME (menu)
    esp_sleep_enable_ext0_wakeup((gpio_num_t)PIN_KEY_NEXT, 0);
    esp_sleep_enable_ext1_wakeup(1ULL << PIN_KEY_HOME, ESP_EXT1_WAKEUP_ALL_LOW);
#endif

    Serial.flush();
    esp_deep_sleep_start();
}
