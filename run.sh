#!/usr/bin/env bash
# One-command launcher for the SideChef Cooking Copilot web demo.
#
#   ./run.sh
#
# It installs backend deps, makes sure the POV videos are present, and starts the server.
# The server serves BOTH the API and the prebuilt web app, so just open the URL it prints.
#
# Before running, put your OpenRouter key in backend/.env  (see backend/.env.example):
#   cd backend && cp .env.example .env   # then edit .env and paste your key
set -e
cd "$(dirname "$0")"

echo "==> Installing backend dependencies…"
python3 -m pip install -q -r backend/requirements.txt

if [ ! -f backend/videos/pov_duck.mp4 ]; then
  echo "==> Fetching POV sample videos…"
  bash backend/videos/fetch_videos.sh
fi

if [ ! -f backend/.env ]; then
  echo "!! backend/.env not found. Create it from backend/.env.example and add your OPENROUTER_API_KEY."
  echo "   (The app still runs with the 'Simulated' action model, but V-JEPA 2 / LLM need the key.)"
fi

echo "==> Starting server on http://localhost:8000  (Ctrl-C to stop)"
cd backend
exec python3 -m uvicorn server:app --port 8000
