#!/data/data/com.termux/files/usr/bin/bash
# Devon on Termux — one-shot setup
# Run: bash setup-termux.sh
set -e

echo "=== Devon Termux Setup ==="

# 1. Base packages
echo "[1/5] Installing base packages..."
pkg update -y
pkg install -y python git curl wget ffmpeg python-numpy tzdata
# python-numpy from pkg is prebuilt — pip would try to compile from source and fail

# 2. Python dependencies (core only — no heavy ML on phone)
echo "[2/5] Installing Python deps..."
# Note: do NOT upgrade pip on Termux — it breaks the python-pip package
pip install pyyaml requests

# 3. Clone Devon (nomorals-2.0)
echo "[3/5] Cloning Devon..."
if [ -d "$HOME/nomorals-2.0" ]; then
  echo "Already exists, pulling latest..."
  cd "$HOME/nomorals-2.0" && git pull
else
  git clone https://github.com/Oluwacutyp/nomorals-2.0.git "$HOME/nomorals-2.0"
  cd "$HOME/nomorals-2.0"
fi

# 4. Install Devon (minimal — phone-friendly, no build-from-source)
echo "[4/5] Installing Devon..."
# setuptools needed for editable install; numpy comes from pkg (prebuilt)
pip install setuptools
pip install -e . --no-build-isolation --no-deps

# 5. Create secrets template
# UNIFIED FORMAT (M-11): ~/.devon-secrets is a DIRECTORY, one file per
# secret, exactly like scripts/setup-secrets.sh creates — the two setups
# are interchangeable and share one loader (setup-secrets.sh load/check,
# which rejects REPLACE_ME/empty/placeholder values with the named error
# SecretNotConfigured). The old format wrote ~/.devon-secrets as a
# SINGLE FILE of `export ...` lines, colliding with the directory of
# the same name; if that file exists it is moved aside, never deleted.
echo "[5/5] Setting up secrets..."
SECRETS_DIR="$HOME/.devon-secrets"
if [ -f "$SECRETS_DIR" ]; then
  echo "NOTE: $SECRETS_DIR exists as a single file (old format) — moving it to $SECRETS_DIR.old-single-file and creating the unified directory format."
  mv "$SECRETS_DIR" "$SECRETS_DIR.old-single-file"
  echo "Your old values are preserved in $SECRETS_DIR.old-single-file — copy them into the per-secret files below."
fi
mkdir -p "$SECRETS_DIR"
chmod 700 "$SECRETS_DIR"
# NOTE: use the NM_-prefixed names below; the old TELEGRAM_BOT_TOKEN /
# TELEGRAM_CHAT_ID names are not read for the chat allowlist.
# One file per secret; the first non-comment line is the value.
# Files are created with REPLACE_ME — the loader refuses to use them
# until you edit in a real value (bash setup-secrets.sh check).
if [ ! -f "$SECRETS_DIR/NM_CHAT_TELEGRAM_BOT_TOKEN" ]; then
  printf '# Telegram bot token from @BotFather\n# Required: yes\nREPLACE_ME\n' > "$SECRETS_DIR/NM_CHAT_TELEGRAM_BOT_TOKEN"
  chmod 600 "$SECRETS_DIR/NM_CHAT_TELEGRAM_BOT_TOKEN"
fi
if [ ! -f "$SECRETS_DIR/NM_CHAT_TELEGRAM_BOT_CHATS" ]; then
  printf '# Your numeric Telegram chat id\n# Required: yes\nREPLACE_ME\n' > "$SECRETS_DIR/NM_CHAT_TELEGRAM_BOT_CHATS"
  chmod 600 "$SECRETS_DIR/NM_CHAT_TELEGRAM_BOT_CHATS"
fi
if [ ! -f "$SECRETS_DIR/NM_PARTNER_PLATFORMS" ]; then
  printf '# Chat platforms to enable\ntelegram-bot\n' > "$SECRETS_DIR/NM_PARTNER_PLATFORMS"
  chmod 600 "$SECRETS_DIR/NM_PARTNER_PLATFORMS"
fi
if [ ! -f "$SECRETS_DIR/NM_HF_TOKEN" ]; then
  printf '# Optional: HuggingFace token for cloud LLM fallback\n# REPLACE_ME\n' > "$SECRETS_DIR/NM_HF_TOKEN"
  chmod 600 "$SECRETS_DIR/NM_HF_TOKEN"
fi
if [ ! -f "$SECRETS_DIR/NM_GROQ_API_KEY" ]; then
  printf '# Optional: Groq key for cloud LLM fallback\n# REPLACE_ME\n' > "$SECRETS_DIR/NM_GROQ_API_KEY"
  chmod 600 "$SECRETS_DIR/NM_GROQ_API_KEY"
fi
echo "Created ~/.devon-secrets/ (directory, 0700; files 0600) — EDIT the files with your tokens!"

echo ""
echo "=== Done! ==="
echo "1. Edit ~/.devon-secrets/NM_CHAT_TELEGRAM_BOT_TOKEN and NM_CHAT_TELEGRAM_BOT_CHATS with your values"
echo "2. Validate: bash ~/nomorals-2.0/scripts/setup-secrets.sh check"
echo "3. Run: source ~/nomorals-2.0/scripts/setup-secrets.sh load && cd ~/nomorals-2.0 && python3 -m nomorals.cli tui"
echo ""
echo "For the full 3.8B local model, see docs/TERMUX_DEPLOY.md section 2-3"
