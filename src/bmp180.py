"""BMP180 barometric pressure / temperature sensor on the Raspberry Pi.

Wiring (shares I2C bus 1 with the ESP32, the BMP180 uses address 0x77):

    BMP180 VIN -> Pi pin 1  (3.3V)   do NOT use 5V, the Pi's I2C pins are 3.3V
    BMP180 GND -> Pi pin 9  (GND)
    BMP180 SDA -> Pi pin 3  (GPIO2 / SDA1)
    BMP180 SCL -> Pi pin 5  (GPIO3 / SCL1)

Check it is seen with `i2cdetect -y 1` (0x77 should appear next to 0x08).
Test: `uv run src/bmp180.py`

Compensation follows the Bosch BMP180 datasheet (section 3.5).
"""

from __future__ import annotations

import struct
import time

from smbus2 import SMBus

ADDR = 0x77
CHIP_ID = 0x55

_REG_CALIB = 0xAA
_REG_CHIP_ID = 0xD0
_REG_CONTROL = 0xF4
_REG_DATA = 0xF6

_CMD_TEMP = 0x2E
_CMD_PRESSURE = 0x34

# Conversion time (seconds) for each oversampling setting 0..3
_PRESSURE_WAIT = (0.005, 0.008, 0.014, 0.026)


def _div(a: int, b: int) -> int:
    """Integer division that truncates toward zero, like C (the datasheet's math)."""
    q = abs(a) // abs(b)
    return q if (a >= 0) == (b >= 0) else -q


class BMP180:
    def __init__(self, bus: SMBus | None = None, bus_num=1, oss=3):
        self.bus = bus if bus is not None else SMBus(bus_num)
        self.oss = oss  # 0 = ultra low power ... 3 = ultra high resolution

        chip_id = self.bus.read_byte_data(ADDR, _REG_CHIP_ID)
        if chip_id != CHIP_ID:
            raise OSError(f"BMP180 not found (chip id 0x{chip_id:02x})")

        calib = bytes(self.bus.read_i2c_block_data(ADDR, _REG_CALIB, 22))
        (
            self.ac1, self.ac2, self.ac3, self.ac4, self.ac5, self.ac6,
            self.b1, self.b2, self.mb, self.mc, self.md,
        ) = struct.unpack(">hhhHHHhhhhh", calib)  # fmt: skip

    def _read_raw_temp(self) -> int:
        self.bus.write_byte_data(ADDR, _REG_CONTROL, _CMD_TEMP)
        time.sleep(0.005)
        msb, lsb = self.bus.read_i2c_block_data(ADDR, _REG_DATA, 2)
        return (msb << 8) | lsb

    def _read_raw_pressure(self) -> int:
        self.bus.write_byte_data(ADDR, _REG_CONTROL, _CMD_PRESSURE + (self.oss << 6))
        time.sleep(_PRESSURE_WAIT[self.oss])
        msb, lsb, xlsb = self.bus.read_i2c_block_data(ADDR, _REG_DATA, 3)
        return ((msb << 16) | (lsb << 8) | xlsb) >> (8 - self.oss)

    def _b5(self, ut: int) -> int:
        x1 = ((ut - self.ac6) * self.ac5) >> 15
        x2 = _div(self.mc << 11, x1 + self.md)
        return x1 + x2

    def read(self) -> tuple[float, float]:
        """Return (temperature in °C, pressure in hPa)."""
        b5 = self._b5(self._read_raw_temp())
        temperature = ((b5 + 8) >> 4) / 10

        up = self._read_raw_pressure()
        oss = self.oss
        b6 = b5 - 4000
        x1 = (self.b2 * ((b6 * b6) >> 12)) >> 11
        x2 = (self.ac2 * b6) >> 11
        x3 = x1 + x2
        b3 = _div(((self.ac1 * 4 + x3) << oss) + 2, 4)
        x1 = (self.ac3 * b6) >> 13
        x2 = (self.b1 * ((b6 * b6) >> 12)) >> 16
        x3 = (x1 + x2 + 2) >> 2
        b4 = (self.ac4 * ((x3 + 32768) & 0xFFFFFFFF)) >> 15
        b7 = (((up - b3) & 0xFFFFFFFF) * (50000 >> oss)) & 0xFFFFFFFF
        p = (b7 * 2) // b4 if b7 < 0x80000000 else (b7 // b4) * 2
        x1 = (p >> 8) * (p >> 8)
        x1 = (x1 * 3038) >> 16
        x2 = (-7357 * p) >> 16
        p = p + ((x1 + x2 + 3791) >> 4)  # Pa

        return temperature, round(p / 100, 2)


if __name__ == "__main__":
    sensor = BMP180()
    while True:
        t, p = sensor.read()
        print(f"temp: {t:.1f} °C   pressure: {p:.2f} hPa")
        time.sleep(1)
