"""
openrouter.py -- tiny OpenRouter chat client (text + vision), no SDK.

Both the LLM alert layer and the VLM that stands in for V-JEPA 2 talk to OpenRouter through here.
The API key is read from the environment (OPENROUTER_API_KEY), optionally loaded from a local
.env file by load_dotenv(); it is never hard-coded.
"""
import os
import json
import urllib.request
import urllib.error

API_URL = "https://openrouter.ai/api/v1/chat/completions"

# Sensible defaults; override via env. gemini-2.5-flash handles both vision and text well and cheap.
VLM_MODEL = os.environ.get("VLM_MODEL", "google/gemini-2.5-flash")
LLM_MODEL = os.environ.get("LLM_MODEL", "google/gemini-2.5-flash")


def load_dotenv(path=None):
    """Load KEY=VALUE lines from a .env file into os.environ (does not overwrite existing vars)."""
    if path is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            os.environ.setdefault(k, v)


def _key():
    key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if not key:
        raise RuntimeError("OPENROUTER_API_KEY is not set (put it in backend/.env or export it).")
    return key


def chat(messages, model=None, temperature=0.0, max_tokens=1024, timeout=90):
    """POST to OpenRouter chat/completions and return the assistant's text content."""
    body = json.dumps({
        "model": model or LLM_MODEL,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }).encode()
    req = urllib.request.Request(
        API_URL, data=body,
        headers={
            "Authorization": f"Bearer {_key()}",
            "Content-Type": "application/json",
            "HTTP-Referer": "http://localhost:5173",   # OpenRouter attribution (optional)
            "X-Title": "SideChef Cooking Copilot",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"OpenRouter HTTP {e.code}: {e.read().decode()[:300]}")
    return data["choices"][0]["message"]["content"]


def vision_message(prompt, b64_jpegs):
    """Build a single user message combining a text prompt with one or more JPEG frames."""
    content = [{"type": "text", "text": prompt}]
    for b in b64_jpegs:
        content.append({
            "type": "image_url",
            "image_url": {"url": f"data:image/jpeg;base64,{b}"},
        })
    return {"role": "user", "content": content}
