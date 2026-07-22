#!/usr/bin/env bash
# Re-download the first-person (POV) cooking clips used by the copilot's video library.
# Source: Internet Archive (free-licensed). Files map to recipes R9 (duck) and R10 (bento).
set -e
cd "$(dirname "$0")"

echo "Fetching POV cooking clips from the Internet Archive…"
curl -L -o pov_duck.mp4  "https://archive.org/download/youtube-inphbadzM_8/inphbadzM_8.mp4"
curl -L -o pov_bento.mp4 "https://archive.org/download/youtube-_ijWsNne2KI/_ijWsNne2KI.mp4"
ls -lh pov_*.mp4
echo "Done."
