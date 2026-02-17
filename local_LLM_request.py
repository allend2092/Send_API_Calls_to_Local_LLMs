import os, json, re, requests, platform, socket
from datetime import datetime

BASE = "http://172.16.0.10:3000"
TOKEN = "sk-<token garbage>"
MODEL = "qwen3:30b"

headers = {
    "Authorization": f"Bearer {TOKEN}",
    "Content-Type": "application/json"
}

hostname = socket.gethostname()
os_name = f"{platform.system()} {platform.release()}"
arch = platform.machine()
now = datetime.utcnow().isoformat() + "Z"

SYSTEM_INSTRUCTIONS = """
You are an automated CLI assistant responding to a Raspberry Pi agent.

STRICT OUTPUT RULES:
- Return ONLY a single JSON object (no prose, no markdown, no code fences, no angle-bracket tags).
- Do NOT include any hidden reasoning or <think>…</think> blocks.
- If you would normally include chain-of-thought, OMIT it entirely and just produce the final JSON.

JSON schema (required keys):
{
  "context": {
    "device": "string",
    "os": "string",
    "arch": "string",
    "hostname": "string",
    "timestamp": "ISO-8601 UTC string"
  },
  "task": "string",
  "plan": ["string", "..."],
  "commands": [
    {
      "cmd": "string",
      "why": "string",
      "cwd": "string",
      "requires_sudo": false
    }
  ],
  "outputs_expected": ["string"],
  "notes": "string"
}
"""

USER_REQUEST = """
Diagnose basic network connectivity on this Pi and summarize what might be wrong.
Focus on DNS, default gateway reachability, and outbound HTTPS on port 443.
"""

payload = {
    "model": MODEL,
    "messages": [
        {"role": "system", "content": SYSTEM_INSTRUCTIONS},
        {"role": "user", "content": f"""Context:
- device: Raspberry Pi (model unknown)
- os: {os_name}
- arch: {arch}
- hostname: {hostname}
- timestamp: {now}

Request:
{USER_REQUEST}

IMPORTANT: Return ONLY the JSON object per schema. No <think>, no prose."""}
    ],
    "temperature": 0.2,
    # If your Open WebUI build honors OpenAI-style response_format, this helps:
    "response_format": {"type": "json_object"},
    "stream": False
}

def strip_think_blocks(text: str) -> str:
    # Remove any <think>...</think> segments (non-greedy, multiline)
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)

def strip_code_fences(text: str) -> str:
    t = text.strip()
    if t.startswith("```"):
        t = "\n".join(t.splitlines()[1:])
    if t.endswith("```"):
        t = "\n".join(t.splitlines()[:-1])
    return t.strip()

def extract_outer_json(text: str) -> str:
    """
    Find the first top-level JSON object by brace matching.
    Useful if the model adds stray text before/after the JSON.
    """
    s = text
    start = s.find("{")
    if start == -1:
        raise ValueError("No '{' found in response")
    depth = 0
    for i in range(start, len(s)):
        ch = s[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return s[start:i+1]
    raise ValueError("Unbalanced JSON braces in response")

resp = requests.post(f"{BASE}/api/chat/completions", headers=headers, json=payload, timeout=180)
resp.raise_for_status()
raw = resp.json()

# Get the content field (OpenAI-style)
content = raw.get("choices", [{}])[0].get("message", {}).get("content", "")
if not content:
    # Fallback: dump whole payload for debugging
    raise RuntimeError(f"Unexpected response: {json.dumps(raw)[:500]}")

# Sanitize: remove <think>, code fences, then extract the top-level JSON
content = strip_think_blocks(content)
content = strip_code_fences(content)
content = extract_outer_json(content)

parsed = json.loads(content)

os.makedirs("/home/pi/Tinman/out", exist_ok=True)
out_path = "/home/pi/Tinman/out/plan.json"
with open(out_path, "w") as f:
    json.dump(parsed, f, indent=2)

print(f"Wrote structured plan to {out_path}")
