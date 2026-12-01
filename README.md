# RaspberryPi 5 for IoT project

For application usage see [app.md](./app.md)

## Note for later research

Maybe use Raspberry OS Lite (without desktop environment) for better efficiency, but will it effect something else?

## Initialization

### Update packages

```sh
sudo apt update
sudo apt upgrade
```

### Use ZSH

```sh
# zsh for better autocomplete
sudo apt install zsh

# omz as zsh plugins manager
sh -c "$(curl -fsSL https://raw.githubusercontent.com/ohmyzsh/ohmyzsh/master/tools/install.sh)"
git clone https://github.com/zdharma-continuum/fast-syntax-highlighting.git \
  ${ZSH_CUSTOM:-$HOME/.oh-my-zsh/custom}/plugins/fast-syntax-highlighting
omz plugin enable fast-syntax-highlighting zsh-syntax-highlighting zsh-autosuggestions

# (Optional) Add the following line to ~/.zshrc
# typeset -g ZSH_AUTOSUGGEST_STRATEGY=(completion)
```

### Setup remote development

```sh
# Tailscale for remote ssh
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up --auth-key=tskey-auth-...
tailscale set --ssh
```

```sh
# Neovim for remote IDE
curl -LO https://github.com/neovim/neovim/releases/latest/download/nvim-linux-arm64.tar.gz
sudo rm -rf /opt/nvim-linux-arm64
sudo tar -C /opt -xzf nvim-linux-arm64.tar.gz

echo "export PATH=\"\$PATH:/opt/nvim-linux-arm64/bin\"" | tee -a ~/.zshrc

# LazyVim for neovim plugins
git clone https://github.com/LazyVim/starter ~/.config/nvim
rm -rf ~/.config/nvim/.git
```

```sh
sudo apt install python3-picamera2 --no-install-recommends
sudo apt install python3-pip
sudo apt install python3-rpi-lgpio
sudo apt install i2c-tools
```

## Pin map

```text
                         Raspberry Pi 5 — 40-pin header
                                 (USB ports at the bottom)

                      3.3V  (1) (2)  5V ──────────── Servo VCC (red)
  ESP32 + BMP180 SDA  GPIO2  (3) (4)  5V
  ESP32 + BMP180 SCL  GPIO3  (5) (6)  GND ─────────── Servo GND (brown)
                      GPIO4  (7) (8)  GPIO14
  ESP32 GND ────────── GND  (9) (10) GPIO15
                     GPIO17 (11) (12) GPIO18 ──────── Servo signal (orange)
                     GPIO27 (13) (14) GND
                     GPIO22 (15) (16) GPIO23
                       3.3V (17) (18) GPIO24
                     GPIO10 (19) (20) GND
                      GPIO9 (21) (22) GPIO25
                     GPIO11 (23) (24) GPIO8
                        GND (25) (26) GPIO7
                      GPIO0 (27) (28) GPIO1
                      GPIO5 (29) (30) GND
                      GPIO6 (31) (32) GPIO12
  Buzzer (+) ──────  GPIO13 (33) (34) GND ─────────── Buzzer (−)
                     GPIO19 (35) (36) GPIO16
                     GPIO26 (37) (38) GPIO20
                        GND (39) (40) GPIO21

  Camera ── CSI ribbon connector

  BMP180 power from the ESP32:
    ESP32 3.3V ── BMP180 VIN
    ESP32 GND  ── BMP180 GND   (ESP32 GND is also tied to Pi pin 9)

  Servo  (SG90 360°)  : 5V power, 3.3V signal from GPIO18 is fine
  Buzzer (passive)    : 3.3V straight from GPIO13 (PWM 400 Hz)

  I2C bus 1:  ESP32 = 0x08,  BMP180 = 0x77   (check with: i2cdetect -y 1)
```

## MQTT Setup

See [MQTT seup](https://github.com/iot-group-20-pi/docs/tree/main/mqtt)

## AWS S3 Setup

1. Create S3 bucket
2. Create a user with the S3 permission to `put object` (if directory bucket also S3 express `create session`)
3. Copy access key ID and secret access key to `.env`

```env
BUCKET_NAME="pi"

AWS_REGION_NAME="ap-southeast-1"
AWS_ACCESS_KEY_ID=""
AWS_SECRET_ACCESS_KEY=""
```
