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
