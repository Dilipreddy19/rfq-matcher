"""
test_api.py
-----------
Run this to diagnose why the Claude API is returning HTTP 400.
It will print the exact error message from Anthropic.
"""

import urllib.request
import urllib.error
import json
import os

api_key = os.environ.get("ANTHROPIC_API_KEY", "")

if not api_key:
    print("❌ API key not set! Run: $env:ANTHROPIC_API_KEY='your-key-here'")
    exit()

print(f"✅ API key found: {api_key[:20]}...")
print("🔄 Sending test request to Claude API...")
print()

payload = json.dumps({
    "model": "claude-sonnet-4-5-20250929",
    "max_tokens": 50,
    "messages": [
        {"role": "user", "content": "Say hello in one word."}
    ]
}).encode()

req = urllib.request.Request(
    "https://api.anthropic.com/v1/messages",
    data=payload,
    headers={
        "Content-Type": "application/json",
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
    },
    method="POST",
)

try:
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read())
        reply = data["content"][0]["text"]
        print(f"✅ SUCCESS! Claude replied: {reply}")
        print()
        print("🎉 Your API key is working correctly.")
        print("   You can now run: python demo_ai_fallback.py")

except urllib.error.HTTPError as e:
    error_body = e.read().decode()
    print(f"❌ HTTP Error {e.code}: {e.reason}")
    print()
    print("Full error from Anthropic:")
    print("-" * 50)
    try:
        error_json = json.loads(error_body)
        print(json.dumps(error_json, indent=2))
    except:
        print(error_body)
    print("-" * 50)
    print()
    print("What this means:")
    if e.code == 400:
        print("  → Bad request. Likely billing not active or model name wrong.")
    elif e.code == 401:
        print("  → Invalid API key. Check you copied the full key.")
    elif e.code == 403:
        print("  → Permission denied. Your plan may not have API access.")
    elif e.code == 429:
        print("  → Rate limit or no credits. Add billing at console.anthropic.com")

except Exception as e:
    print(f"❌ Unexpected error: {e}")
