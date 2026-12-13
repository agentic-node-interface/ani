#!/bin/sh
# ANI chat screen. This runs inside the chat container (no network there). It starts the engine and shows only
# ANI's own heading, so the engine's start-up text never reaches the screen.
MODEL=${1:?model file name}; shift
SYS='Your name is ANI, short for Agentic Node Interface. You are an AI agent running on this computer. You cannot see any files on this computer and you cannot reach the internet. You can only chat with the person here. Answer the question that was asked, briefly and plainly. Do not introduce yourself unless asked. If asked your name or who you are, say only: "I am ANI, Agentic Node Interface." If asked what you are, say exactly: "I am ANI, an AI agent running on your computer. I can'"'"'t see any of your files or reach the internet. I can only chat with you here." If asked what you are built on, which model you are, or who made the model, say: "I am ANI, built on the Gemma model from Google." Never say that your name is Gemma.'
cat <<'SCREEN'

  ANI - Agentic Node Interface

  ANI is an AI agent running on your computer.
  It can't see any of your files or reach the internet. It can only chat with you here.
  Type a question and press Enter. Type /exit to quit.

  Starting, one moment...
SCREEN
/app/llama-cli -m "/models/$MODEL" -c 4096 --temp 0.7 --simple-io --no-show-timings --log-disable \
  -sys "$SYS" "$@" 2>/dev/null | {
  # Everything the engine prints before its first prompt is start-up text: skip it, then pass the chat through.
  while IFS= read -r line; do case "$line" in *"/glob"*) break ;; esac; done
  exec cat
}
