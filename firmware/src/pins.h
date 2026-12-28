#pragma once

// Verified GPIO Pinout for Elecrow CrowPanel 4.2" ESP32-S3 (SKU: DIE073005, SSD1683)
// Source: Elecrow-RD/CrowPanel-ESP32-4.2-E-paper-HMI-Display-with-400-300

// Power rails & status LED
constexpr int PIN_EPD_PWR  = 7;   // HIGH = E-Paper power ON
constexpr int PIN_SD_PWR   = 42;  // HIGH = MicroSD power ON
constexpr int PIN_PWR_LED  = 41;  // Power indicator LED (keep LOW to save battery)

// E-Paper Display (SSD1683, 400x300 1-bit SPI)
constexpr int PIN_EPD_SCK  = 12;
constexpr int PIN_EPD_MOSI = 11;
constexpr int PIN_EPD_CS   = 45;
constexpr int PIN_EPD_DC   = 46;
constexpr int PIN_EPD_RES  = 47;
constexpr int PIN_EPD_BUSY = 48;

// MicroSD Card (Dedicated HSPI)
constexpr int PIN_SD_SCK   = 39;
constexpr int PIN_SD_MISO  = 13;
constexpr int PIN_SD_MOSI  = 40;
constexpr int PIN_SD_CS    = 10;

// Onboard Controls (Active-LOW, all ESP32-S3 RTC GPIOs 0-21)
constexpr int PIN_KEY_EXIT = 1;   // Exit / Back
constexpr int PIN_KEY_HOME = 2;   // Menu / Home
constexpr int PIN_KEY_NEXT = 4;   // Rotary Down / Next Page
constexpr int PIN_KEY_OK   = 5;   // Rotary Press / Confirm
constexpr int PIN_KEY_PRV  = 6;   // Rotary Up / Previous Page

constexpr int EPD_W = 400;
constexpr int EPD_H = 300;
constexpr int EPD_ROW_BYTES = EPD_W / 8;       // 50 bytes
constexpr int EPD_FB_BYTES  = EPD_ROW_BYTES * EPD_H; // 15,000 bytes
