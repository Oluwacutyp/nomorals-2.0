#!/bin/bash
# Devon Secrets Setup — run once on a fresh machine.
# Creates ~/.devon-secrets/ (a DIRECTORY, one file per secret — the same
# format scripts/termux/setup-termux.sh creates, so the two setups are
# interchangeable) with 0700 on the directory and 0600 on each file.
# Fill in your values, then load them with: bash setup-secrets.sh load
#
# Usage:
#   bash setup-secrets.sh        # create the template files (REPLACE_ME)
#   bash setup-secrets.sh load   # validate + export every secret, or fail
#   bash setup-secrets.sh check  # validate only, exit non-zero on placeholders
#
# Load-time validation (M-11): a secret whose value is empty,
# REPLACE_ME, or any other placeholder is rejected with the named error
# "SecretNotConfigured: <NAME>" — an unedited setup never silently
# authenticates with the literal string "REPLACE_ME".

SECRETS_DIR="$HOME/.devon-secrets"

# --- placeholder detection (shared by load/check) ---------------------------
# Values that mean "not filled in yet". Add new placeholder spellings here.
is_placeholder() {
  case "$1" in
    "" | "REPLACE_ME" | *"REPLACE_ME"* | *"your-"* | *"YOUR_"* \
      | *"placeholder"* | *"PLACEHOLDER"* | *"changeme"* | *"CHANGEME"* \
      | *"example"* | *"EXAMPLE"*)
      return 0 ;;
    *) return 1 ;;
  esac
}

# --- load one secrets directory into the current shell ----------------------
# Usage (sourced): source setup-secrets.sh load   — or run it as a
# subprocess for `check`. Quoted throughout: secret values with spaces,
# glob characters, or shell metacharacters are exported verbatim.
load_secrets() {
  local dir="${1:-$SECRETS_DIR}"
  local f name value
  if [ ! -d "$dir" ]; then
    echo "ERROR SecretNotConfigured: secrets directory $dir does not exist (run: bash setup-secrets.sh)" >&2
    return 1
  fi
  # The directory must not be group/world readable: secrets live here.
  chmod 700 "$dir" 2>/dev/null || true
  for f in "$dir"/*; do
    [ -f "$f" ] || continue
    name="$(basename "$f")"
    # First non-comment, non-empty line is the value.
    value="$(grep -v '^[[:space:]]*#' "$f" | grep -v '^[[:space:]]*$' | head -n 1)"
    if is_placeholder "$value"; then
      # Optional secrets (files marked "# Required: no") may stay
      # unfilled — they are simply not exported. Required (or
      # unmarked) secrets are rejected with the named error.
      if grep -q 'Required: no' "$f" 2>/dev/null; then
        continue
      fi
      echo "ERROR SecretNotConfigured: $name is not configured (value is empty or a placeholder in $f) — edit the file with your real key" >&2
      return 1
    fi
    export "$name=$value"
  done
  return 0
}

# When this file is sourced (the load path), `return` instead of
# `exit` — exiting would close the caller's shell. This must be inline
# at the top level: a `return` inside a helper function would only
# return from the helper and fall through into create mode.
_sourced() { [ "${BASH_SOURCE[0]:-}" != "${0:-}" ]; }

if [ "${1:-}" = "load" ] || [ "${1:-}" = "check" ]; then
  if [ "${1:-}" = "check" ]; then
    # check: validate in a subshell so nothing is exported on failure.
    if ( load_secrets "$SECRETS_DIR" ); then
      echo "secrets OK: all files in $SECRETS_DIR have real values"
      _code=0
    else
      _code=1
    fi
    if _sourced; then return "$_code"; else exit "$_code"; fi
  fi
  load_secrets "$SECRETS_DIR"
  _code=$?
  if _sourced; then return "$_code"; else exit "$_code"; fi
fi

# --- create mode (default) --------------------------------------------------
mkdir -p "$SECRETS_DIR"
chmod 700 "$SECRETS_DIR"

# Format: "FILENAME|Description|Required?"
declare -a SECRETS=(
  # --- Core / Chat ---
  "TELEGRAM_BOT_TOKEN|Telegram bot token from @BotFather|yes"
  "GROQ_API_KEY|Groq API key (LLM fallback)|yes"
  "OPENROUTER_API_KEY|OpenRouter key (model failover)|no"
  "HF_TOKEN|HuggingFace token (model downloads)|yes"

  # --- Trading ---
  "EXNESS_API_KEY|Exness API key|no"
  "EXNESS_PRIVATE_KEY|Exness Ed25519 private key|no"
  "EXNESS_ACCOUNT_ID|Exness account ID|no"
  "BINANCE_API_KEY|Binance (crypto data)|no"
  "BINANCE_API_SECRET|Binance secret|no"

  # --- Search & Research ---
  "TAVILY_API_KEY|Tavily search|no"
  "SERPER_API_KEY|Serper search|no"
  "EXA_API_KEY|Exa search|no"
  "BRAVE_SEARCH_API_KEY|Brave search|no"

  # --- Media / AI Generation ---
  "LEONARDO_API_KEY|Leonardo image gen|no"
  "KLING_API_KEY|Kling video gen|no"
  "MINIMAX_API_KEY|MiniMax video gen|no"
  "NANO_BANANA_API_KEY|Nano Banana image gen|no"
  "GOOGLE_FLOW_API_KEY|Google Flow video|no"
  "GEMINI_API_KEY|Google Gemini|no"
  "ANTHROPIC_API_KEY|Anthropic Claude|no"
  "DEEPSEEK_API_KEY|DeepSeek|no"
  "OPENAI_API_KEY|OpenAI|no"

  # --- Finance Data ---
  "ALPHA_VANTAGE_API_KEY|Alpha Vantage stocks|no"
  "FINNHUB_API_KEY|Finnhub stocks|no"

  # --- Social ---
  "TWITTER_API_KEY|X/Twitter|no"
  "DISCORD_BOT_TOKEN|Discord bot|no"

  # --- Utilities ---
  "CAPTCHA_API_KEY|2Captcha / CapSolver|no"
  "DUFFEL_API_KEY|Duffel flights|no"
  "FOOTBALL_DATA_API_KEY|Football data|no"
)

echo "Setting up secrets in $SECRETS_DIR"
echo ""

for entry in "${SECRETS[@]}"; do
  IFS='|' read -r filename desc required <<< "$entry"
  filepath="$SECRETS_DIR/$filename"

  if [ -f "$filepath" ]; then
    echo "  SKIP  $filename (already exists)"
  else
    echo "# $desc" > "$filepath"
    echo "# Required: $required" >> "$filepath"
    echo "# Replace this line with your actual key" >> "$filepath"
    echo "REPLACE_ME" >> "$filepath"
    chmod 600 "$filepath"
    echo "  CREATED $filename"
  fi
done

echo ""
echo "Done. Now edit each file in $SECRETS_DIR and replace REPLACE_ME with your real key."
echo "Example: nano $SECRETS_DIR/TELEGRAM_BOT_TOKEN"
echo ""
echo "To load all secrets into your shell (validated — placeholders are rejected):"
echo "  source scripts/setup-secrets.sh load   # from the repo root"
echo "  bash setup-secrets.sh load             # validates, but does not export into your shell"
echo ""
echo "To check without exporting:"
echo "  bash setup-secrets.sh check"
