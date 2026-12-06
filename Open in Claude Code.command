#!/bin/zsh
# Double-click: opens the Marvis project in Claude Code, ready for your prompts.
source ~/.zshrc 2>/dev/null
cd "$(dirname "$0")" || exit 1
if ! command -v claude >/dev/null 2>&1; then
  echo "Claude Code is not installed. Install it with: npm install -g @anthropic-ai/claude-code"
  read -k1 "?Press any key to close…"; exit 1
fi
echo "Marvis project — Claude Code is starting…"
exec claude
