"""Daily media task v15 — unified YouTube+Facebook scheduling, optional background music, Gemini 3.x/Groq fallback, verified uploads."""

import asyncio
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
import wave
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

def env_int(name, default):
    raw = (os.getenv(name) or "").strip().lower().replace("%", "").replace("hz", "")
    try:
        return int(float(raw))
    except ValueError:
        return default

def env_float(name, default):
    try:
        return float((os.getenv(name) or "").strip())
    except ValueError:
        return default

def env_bool(name, default):
    raw = (os.getenv(name) or "").strip().lower()
    return default if raw == "" else raw in ("1", "true", "yes", "on")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
YT_CLIENT_ID = os.getenv("YOUTUBE_CLIENT_ID", "")
YT_CLIENT_SECRET = os.getenv("YOUTUBE_CLIENT_SECRET", "")
YT_REFRESH_TOKEN = os.getenv("YOUTUBE_REFRESH_TOKEN", "")
FB_PAGE_ID = os.getenv("FB_PAGE_ID", "")
FB_PAGE_ACCESS_TOKEN = os.getenv("FB_PAGE_ACCESS_TOKEN", "")
FB_API_VERSION = os.getenv("FB_API_VERSION", "v26.0")
FB_ONLY = env_bool("FB_ONLY", False)

FB_RSS_ENABLED = env_bool("FB_RSS_ENABLED", False)
GH_TOKEN = os.getenv("GH_TOKEN", "")
REPO = os.getenv("GITHUB_REPOSITORY", "")
FB_RELEASE_TAG = os.getenv("FB_RELEASE_TAG", "fb-latest")
FB_FEED_KEEP = env_int("FB_FEED_KEEP", 20)
FB_ASSET_KEEP = env_int("FB_ASSET_KEEP", 45)
FEED_PATH = Path("state/fb_feed.xml")

# Unified scheduler settings (YouTube publishAt + Facebook RSS pubDate)
SCHEDULE_SLOTS_PATH = Path("state/scheduled_slots.json")
SCHEDULE_ENABLED = env_bool("SCHEDULE_ENABLED", True)
SCHEDULE_BUFFER_DAYS = env_int("SCHEDULE_BUFFER_DAYS", 3)
SCHEDULE_MAX_PENDING = env_int("SCHEDULE_MAX_PENDING", 30)
SCHEDULE_SLOTS_PHT = [int(x) for x in (os.getenv("SCHEDULE_SLOTS_PHT") or "10,17").split(",") if x.strip().isdigit()] or [10, 17]

_gm = (os.getenv("GEMINI_MODEL") or "").strip()
GEMINI_MODELS = [_gm] if (_gm and not _gm.startswith("gemini-2.5") and not _gm.startswith("gemini-2.0")) else [
    "gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash",
    "gemini-3.5-flash-lite", "gemini-flash-latest"]
_grm = (os.getenv("GROQ_MODEL") or "").strip()
GROQ_MODELS = [_grm] if _grm else [
    "llama-3.3-70b-versatile", "qwen/qwen3-32b", "openai/gpt-oss-120b"]

PRIVACY = (os.getenv("PRIVACY") or "public").strip().lower()
DRY_RUN = env_bool("DRY_RUN", False)
DISCLOSE_SYNTHETIC = env_bool("DISCLOSE_SYNTHETIC", False)
PAUSE_UPLOADS = env_bool("PAUSE_UPLOADS", False)
MAX_UPLOADS_PER_DAY = env_int("MAX_UPLOADS_PER_DAY", 3)

VOICE_RATE = env_int("VOICE_RATE", 20)
VOICE_PITCH = env_int("VOICE_PITCH", 10)
SCENE_THRESHOLD = env_float("SCENE_THRESHOLD", 0.4)
HOOK_SFX = env_bool("HOOK_SFX", False)
HOOK_BOOST = env_float("HOOK_BOOST", 1.25)
GROUP_MODE = (os.getenv("GROUP_MODE") or "cut").strip().lower()

WORK = Path("work")
STATE = Path("state/history.json")
MEDIA_DIRS = [Path("media"), Path("backgrounds")]
MUSIC_DIR = Path("music")
MUSIC_EXTS = {".mp3", ".m4a", ".wav", ".ogg", ".flac"}
MUSIC_VOLUME = env_float("MUSIC_VOLUME", 0.20)
MUSIC_FADE_IN = env_float("MUSIC_FADE_IN", 1.5)
MUSIC_FADE_OUT = env_float("MUSIC_FADE_OUT", 3.0)

FONT_DIR = "fonts"
TAIL = 0.40
MIN_WORDS, MAX_WORDS = 90, 210
MIN_SECONDS, MAX_SECONDS = 15.0, 175.0
FB_MAX_SECONDS = env_int("FB_MAX_SECONDS", 175)

PAUSE_SCALE = env_float("PAUSE_SCALE", 1.0)
PAUSES = {k: v * PAUSE_SCALE for k, v in
          {"none": 0.10, "short": 0.32, "beat": 0.70, "long": 1.20}.items()}
GROUP_MAX_WORDS = 45
GROUP_RATE_GAP = 8
GROUP_PITCH_GAP = 4
MAX_RATE_STEP = 10
MAX_PITCH_STEP = 4
SILENCE_LEVEL = 250
GAP_WARN, GAP_FAIL = 0.6, 1.2

def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)

PERSPECTIVES = [
    "FIRST-PERSON: The narrator is telling their own experience. Use 'I', 'me', 'my'.",
    "THIRD-PERSON: The narrator is observing someone else. Use 'He', 'She', 'They', or a specific name."
]

GENRES = [
    "a first love that ended suddenly", "watching them move on while you're still healing",
    "loving someone who chose someone else", "a situationship that broke you slowly",
    "the one who got away", "a friendship that quietly became more",
    "the last conversation before they left", "a breakup with no closure",
    "seeing them happy with someone new", "a promise that was never kept",
    "growing apart from your person", "an unrequited love that lasted years",
    "an almost-love story", "the moment you knew it was over",
    "a friendship that quietly ended", "losing a best friend with no reason",
    "the group that slowly stopped texting", "a friendship that changed after one night",
    "the friend who knew you before you changed", "the friend you'd take a bullet for",
    "the last day of school, quietly", "a teacher who saw you",
    "a moment in the hallway you still think about", "the friend group that didn't survive graduation",
    "the version of you in that classroom", "a random Tuesday that changed everything",
    "an ordinary night that you still think about", "a small decision that changed your life",
    "the day you stopped trying", "the moment you forgave yourself",
    "a stranger who changed your day", "the version of you that no longer exists",
    "a place that no longer feels like home", "a phone call you'll never forget",
    "the ordinary day you'll remember forever", "the last time you did something you'd done a thousand times",
    "leaving a city you loved", "the realization that time moves faster than you do",
    "the moment you realized your parents were people", "growing up in a small town",
    "a conversation with your younger self", "the last night before everything was different",
    "a family dinner where something shifted", "the day you moved out of your childhood home",
]

SETTINGS = [
    "a rainy city sidewalk", "an empty apartment after they moved out",
    "the coffee shop where you first met", "a shared bedroom that no longer smells like them",
    "a phone screen at 3am, typing and deleting a message", "a wedding you weren't invited to",
    "a train ride home from saying goodbye", "a bedroom with a photo still on the wall",
    "a city you moved to for them", "a party where you see them again",
    "an old photo album on a shelf", "a playlist you can't delete",
    "their favorite restaurant, alone", "an old jacket still hanging in your closet",
    "a call that goes straight to voicemail", "the last bus home on a Tuesday",
    "the passenger side of their car", "a rooftop at sunset",
    "the hallway of your old high school", "a corner store at 1am",
    "the back seat of a friend's car", "the kitchen of your childhood home",
    "a park bench you always sat at", "a group chat that went quiet",
    "a late-night drive with no destination", "a restaurant that closed down",
    "the porch of your parents' house", "a bus stop in the rain",
    "the last row of a movie theater", "an empty classroom after the bell",
    "a street you walked every day for years", "an old library you used to study in",
    "a corner store on a Tuesday night", "a friend's kitchen at 2am",
    "a parking lot outside a closing store", "a long car ride in silence",
]

HOOK_STYLES = [
    "A confession: \"I loved someone for <specific time> and they never knew.\"",
    "A witness account: \"I watched her fall in love. I watched her break.\"",
    "A memory: \"It was a Tuesday in October when everything fell apart.\"",
    "A count: \"Three hundred days since she left. He stopped counting.\"",
    "A contradiction: \"Everyone said they were perfect. They were wrong.\"",
    "A sensory detail: \"The coffee was cold, the rain was loud, and she was gone.\"",
    "A realization: \"The worst part wasn't the breakup. It was how quiet the apartment got.\"",
    "A painful question: \"When did they stop being friends?\"",
    "A direct statement: \"He still has her old jacket hanging in the closet.\"",
    "A memory that starts ordinary: \"It was a regular Friday night. Nothing was supposed to happen.\"",
    "A small moment: \"She remembered the exact song playing in the car that night.\"",
    "A goodbye: \"He didn't know it was the last time he'd see her.\"",
    "A friend memory: \"They used to talk every day. Now they just like each other's posts.\"",
    "A specific time: \"At 3:07 p.m., the hallway went silent.\"",
    "An ordinary detail: \"He kept the receipt from their first date.\"",
    "A question: \"When did they stop saying goodnight?\"",
]

TWISTS = [
    "the narrator was the one who ended it, and only now realizes they regret it",
    "the person they loved reached out on the exact day the narrator stopped waiting",
    "the friend who 'warned' the narrator was secretly in love with them",
    "the narrator pushed them away, and only now sees it",
    "the relationship wasn't as perfect as the narrator remembers it",
    "the narrator never actually told them how they felt",
    "the message they wrote was never sent",
    "the memory is more beautiful now than the moment ever was",
    "the narrator was the friend who disappeared",
    "the moment wasn't about the other person at all",
    "the ordinary day was the last normal one",
    "the person the narrator was trying to impress never even noticed",
    "the change happened slowly and they only noticed it at the end",
    "the 'small moment' was the whole point",
    "the narrator was grieving a version of themselves, not the other person",
    "the other person was going through the same thing, silently, at the same time",
]

ENDINGS = [
    "a last line that quietly accepts what happened",
    "a last line that turns the pain into something almost peaceful",
    "a last line that echoes the hook and closes the loop",
    "a last line addressed to the viewer",
    "a last line that reveals they still aren't over it",
    "a last line that shows a small, real sign of moving on",
    "a last line that admits the truth they'd been avoiding",
    "a last line that reframes the whole story with one word",
]

FORMAT_ROTATION = [
    "a story told in past tense, calm and precise",
    "a story told in present tense as it's relived",
    "a series of moments strung together like a memory",
    "a quiet, level account of the end",
    "a story told backwards, from the end to the beginning",
    "a diary entry being read aloud",
]

EMOTIONS = ["neutral", "nervous", "sad", "whisper", "shout", "happy",
            "tender", "broken", "reflective", "angry", "nostalgic", "hopeful"]

OK_LABELS = {"rule", "rules", "note", "warning", "sign", "update", "reminder", "remember", "important",
             "caution", "tip", "fact", "day", "night", "step", "number", "last", "first", "second", "third"}

EMOTION_OFFSETS = {
    "neutral": (0, 0, 0), "nervous": (6, 3, 0), "sad": (-10, -4, -5), "whisper": (-6, -1, -25),
    "shout": (4, 8, 25), "happy": (4, 3, 4), "tender": (-4, -2, -8), "broken": (-12, -6, -10),
    "reflective": (-6, -2, -3), "angry": (4, -2, 12), "nostalgic": (-8, -3, -5), "hopeful": (2, 2, 3),
}

MALE_VOICES = ["en-US-GuyNeural", "en-US-ChristopherNeural", "en-US-EricNeural",
               "en-US-RogerNeural", "en-US-SteffanNeural", "en-US-AndrewNeural", "en-US-BrianNeural"]
FEMALE_VOICES = ["en-US-JennyNeural", "en-US-AriaNeural", "en-US-MichelleNeural",
                 "en-US-AvaNeural", "en-US-EmmaNeural"]

BLOCKLIST = re.compile(
    r"\b(suicide|kill myself|self[- ]harm|rape|raped|molest\w*|porn\w*|nude|naked|sexual\w*|"
    r"cocaine|heroin|meth|terroris\w*|bomb|nazi|child abuse|gore|gory|dismember\w*|mutilat\w*|"
    r"decapitat\w*|beheaded|tortur\w*)\b", re.I)

CLICHES = re.compile(
    r"(little did i know|butterflies in my stomach|in that moment|i couldn't help but|"
    r"it felt like forever|the one that got away|my heart shattered|a piece of me died|"
    r"butterflies in my chest|on top of the world|everything happens for a reason|"
    r"time heals all wounds|head over heels|walking on air|heart skipped a beat|"
    r"heart pounded|sent chills down|shivers down my spine|blood ran cold|"
    r"to this day|i never believed)", re.I)

BAD_OPENERS = re.compile(
    r"^(hey|hi|hello|welcome|so|okay|ok|alright|have you ever|let me tell you|this is a story)\b",
    re.I)

GRADES = [
    None,
    "eq=contrast=1.05:brightness=0.02:saturation=1.15:gamma=0.96",
    "eq=contrast=1.08:brightness=-0.01:saturation=0.90:gamma=1.05",
    "curves=preset=medium_contrast",
    "curves=preset=lighter",
    "colorchannelmixer=rr=0.95:gg=0.98:bb=1.08",
]
AMBIENCE_POOL = ["off", "off", "room", "rain", "wind"]

def load_history():
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return []

def save_history(history):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(history[-300:], indent=1))

def log_skip(reason):
    path = STATE.parent / "skips.json"
    skips = []
    try:
        skips = json.loads(path.read_text())
    except Exception:
        pass
    skips.append({"date": time.strftime("%Y-%m-%d %H:%M:%S"), "reason": reason})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(skips[-100:], indent=1))

def normalize_script_text(script):
    text = " ".join(l["text"] for l in script["script"]).lower()
    text = re.sub(r"[^a-z' ]", " ", text)
    return re.sub(r"\s+", " ", text).strip()

def ngrams_from_text(text, n=4):
    text = re.sub(r"[^a-z' ]", " ", text.lower())
    toks = text.split()
    return set(tuple(toks[i:i + n]) for i in range(len(toks) - n + 1))

def _norm3(s):
    return " ".join(re.findall(r"[a-z']+", s.lower())[:3])

def channel_distinctiveness(script, history):
    new_text = normalize_script_text(script)
    new_4g = ngrams_from_text(new_text, 4)
    new_opener = _norm3(script["script"][0]["text"])
    new_end_3g = ngrams_from_text(script["script"][-1]["text"], 3)

    max_4g = 0.0
    opener_match = False
    max_end = 0.0

    for h in history[-50:]:
        old_text = h.get("script_text", "")
        if old_text:
            old_4g = ngrams_from_text(old_text, 4)
            if new_4g and old_4g:
                overlap = len(new_4g & old_4g) / len(new_4g | old_4g)
                max_4g = max(max_4g, overlap)
        if h.get("opener_3w") and _norm3(h.get("opener_3w", "")) == new_opener:
            opener_match = True
        old_end = h.get("end_line", "")
        if old_end:
            old_end_3g = ngrams_from_text(old_end, 3)
            if new_end_3g and old_end_3g:
                sim = len(new_end_3g & old_end_3g) / len(new_end_3g | old_end_3g)
                max_end = max(max_end, sim)

    return {
        "max_4g_overlap": round(max_4g, 3),
        "opener_match": opener_match,
        "max_end_overlap": round(max_end, 3),
    }

def words_of(text):
    return set(re.findall(r"[a-z']+", text.lower()))

def too_similar(title, recent_titles):
    a = words_of(title)
    for t in recent_titles:
        b = words_of(t)
        if a and b and len(a & b) / len(a | b) > 0.6:
            return True
    return False

def pick_fresh(pool, recent):
    fresh = [p for p in pool if p not in recent]
    return random.choice(fresh or pool)

def pick_format(history):
    n = len(history)
    return FORMAT_ROTATION[(n // 7) % len(FORMAT_ROTATION)]

def build_prompt(recent_titles, history):
    return "", {}

def extract_json(text):
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    try:
        return json.loads(text)
    except Exception:
        start = text.find("{")
        if start == -1:
            raise ValueError("no JSON found in model output")
        depth = 0
        in_str = False
        escape = False
        for i in range(start, len(text)):
            c = text[i]
            if in_str:
                if escape:
                    escape = False
                elif c == "\\":
                    escape = True
                elif c == '"':
                    in_str = False
            else:
                if c == '"':
                    in_str = True
                elif c == "{":
                    depth += 1
                elif c == "}":
                    depth -= 1
                    if depth == 0:
                        return json.loads(text[start:i + 1])
        raise ValueError("no complete JSON object found in model output")

def clean_text(t):
    t = re.sub(r"\[[^\]]{0,40}\]", " ", str(t))
    t = re.sub(r"[\U00010000-\U0010ffff]", "", t)
    t = re.sub(r"[*_#`~<>{}\\|\[\]]", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return re.sub(r"\s+([.,!?;:])", r"\1", t)

def enforce_pitch(lines):
    new_lines = []
    for l in lines:
        text = l["text"]
        if len(text.split()) > 18 and ". " in text and not re.search(r'["\u201c\u201d]', text):
            parts = text.split(". ")
            for i, part in enumerate(parts):
                if part.strip():
                    new_lines.append({
                        "text": part.strip() + ("." if i < len(parts) - 1 else ""),
                        "emotion": l["emotion"],
                        "pause": "short" if i < len(parts) - 1 else l["pause"]
                    })
            continue
        new_lines.append(l)
    return new_lines

def polish_delivery(lines):
    n = len(lines)
    if lines[0]["pause"] == "long":
        lines[0]["pause"] = "beat"
    if lines[0]["pause"] == "none":
        lines[0]["pause"] = "short"
    longs, big = 0, (1 if lines[0]["pause"] == "beat" else 0)
    for l in lines[1:]:
        if l["pause"] == "long":
            longs += 1
            if longs > 2:
                l["pause"] = "beat"
        if l["pause"] in ("beat", "long"):
            big += 1
            if big > 4:
                l["pause"] = "short"
    lines[-1]["pause"] = "short"
    for l in lines[1:-1]:
        if l["text"].endswith((",", "—", "-", ";", ":")) and l["pause"] != "none":
            l["text"] = l["text"].rstrip(",— -;:") + "."
    for l in lines[:-1]:
        if l["pause"] == "none" and l["text"].endswith("."):
            l["text"] = l["text"][:-1] + ","
    allowed, seen = max(1, n // 3), 0
    for l in lines[1:]:
        if "!" in l["text"]:
            seen += 1
            if seen > allowed:
                l["text"] = l["text"].replace("!", ".")
    caps = 0

    def soften(m):
        nonlocal caps
        caps += 1
        return m.group(0) if caps <= 5 else m.group(0).lower()
    for l in lines:
        l["text"] = re.sub(r"\b[A-Z]{2,}\b", soften, l["text"])

def validate_script(d, recent_titles):
    title = clean_text(d.get("title", ""))
    if not title:
        raise ValueError("missing title")
    if len(title) > 95:
        title = title[:95].rsplit(" ", 1)[0]
    gender = str(d.get("narrator_gender", "male")).lower()
    if gender not in ("male", "female"):
        gender = "male"
    lines = []
    for ln in d.get("script", []):
        text = clean_text(ln.get("text", ""))
        emo = str(ln.get("emotion", "neutral")).lower()
        if not text or len(text) > 220 or len(text.split()) > 24:
            raise ValueError("bad script line")
        label = re.match(r"^([A-Z][a-z]{1,14}):\s", text)
        if label and label.group(1).lower() not in OK_LABELS:
            raise ValueError("speaker label found")
        pause = str(ln.get("pause", "short")).lower()
        lines.append({"text": text, "emotion": emo if emo in EMOTIONS else "neutral",
                      "pause": pause if pause in PAUSES else "short"})
    if not 8 <= len(lines) <= 20:
        raise ValueError("line count out of range")
    hook = lines[0]["text"]
    if hook.endswith("...") and len(hook.split()) <= 8:
        raise ValueError("hook unfinished")
    if BAD_OPENERS.match(hook):
        raise ValueError("weak hook opener")
    if len(hook.split()) > 16:
        raise ValueError("hook too long")
    n_words = sum(len(l["text"].split()) for l in lines)
    if not MIN_WORDS <= n_words <= MAX_WORDS:
        raise ValueError(f"word count {n_words} out of range")
    blob = " ".join([title] + [l["text"] for l in lines] + [str(d.get("summary", ""))])
    if BLOCKLIST.search(blob):
        raise ValueError("blocked word found")
    found = CLICHES.search(blob)
    if found:
        raise ValueError(f"cliche found: {found.group(0)}")
    if too_similar(title, recent_titles):
        raise ValueError("too similar to recent title")
    seen_extra = False
    for l in lines[1:]:
        if l["emotion"] == "shout":
            if seen_extra:
                l["emotion"] = "sad"
            seen_extra = True
    lines = enforce_pitch(lines)
    polish_delivery(lines)
    return {
        "title": title,
        "summary": clean_text(d.get("summary", ""))[:300],
        "hashtags": [re.sub(r"[^A-Za-z0-9]", "", str(h)).lower() for h in d.get("hashtags", [])
                     if re.sub(r"[^A-Za-z0-9]", "", str(h))][:3],
        "keywords": [clean_text(k)[:40] for k in d.get("keywords", []) if clean_text(k)][:8],
        "narrator_gender": gender,
        "script": lines,
    }

def log_warnings(script):
    n_words = sum(len(l["text"].split()) for l in script["script"])
    n_lines = len(script["script"])
    if n_lines and n_words / n_lines > 14:
        log(f"  warn: avg words/line {n_words / n_lines:.1f} (high)")
    if n_words > 175:
        log(f"  warn: word count {n_words} (long)")
    if n_words < 110:
        log(f"  warn: word count {n_words} (short)")

def call_gemini(prompt, model):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json"}}
    try:
        r = requests.post(url, headers={"x-goog-api-key": GEMINI_API_KEY},
                          json=body, timeout=75)
    except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
        raise RuntimeError(f"Gemini timeout/conn ({model}): {str(e)[:120]}")
    if r.status_code in (429, 500, 502, 503, 504):
        raise RuntimeError(f"Gemini {r.status_code} overloaded ({model})")
    r.raise_for_status()
    data = r.json()
    candidates = data.get("candidates") or []
    if not candidates:
        raise RuntimeError(f"Gemini blocked/empty response ({model}): {str(data)[:200]}")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    if not parts:
        raise RuntimeError(f"Gemini no content ({model}): {str(candidates[0])[:200]}")
    return "".join(p.get("text", "") for p in parts if not p.get("thought"))

def call_groq(prompt, model):
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {"Authorization": f"Bearer {GROQ_API_KEY}"}
    body = {"model": model, "temperature": 1.0,
            "messages": [{"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"}}
    try:
        r = requests.post(url, headers=headers, json=body, timeout=60)
        if r.status_code == 400:
            body.pop("response_format", None)
            r = requests.post(url, headers=headers, json=body, timeout=60)
    except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as e:
        raise RuntimeError(f"Groq timeout/conn ({model}): {str(e)[:120]}")
    if r.status_code in (429, 500, 502, 503, 504):
        raise RuntimeError(f"Groq {r.status_code} ({model}): {r.text[:120]}")
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]

def call_llm(provider, model, prompt):
    return call_gemini(prompt, model) if provider == "gemini" else call_groq(prompt, model)

def get_script(history):
    recent = [h.get("title", "") for h in history][-40:]
    attempts = []
    if GEMINI_API_KEY:
        attempts += [("gemini", m) for m in GEMINI_MODELS]
    if GROQ_API_KEY:
        attempts += [("groq", m) for m in GROQ_MODELS]
    if not attempts:
        raise RuntimeError("Add GEMINI_API_KEY or GROQ_API_KEY")
    last = None
    for i in range(max(8, len(attempts) + 3)):
        provider, model = attempts[i % len(attempts)]
        try:
            log(f"Writing story with {provider} / {model} (try {i + 1})")
            prompt, dna = build_prompt(recent, history)
            log(f"  perspective: {dna['perspective'][:30]} | genre: {dna['genre']}")
            script = validate_script(extract_json(call_llm(provider, model, prompt)), recent)
            script["dna"] = dna
            d = channel_distinctiveness(script, history)
            if d["max_4g_overlap"] > 0.30:
                raise ValueError(f"4-gram overlap {d['max_4g_overlap']:.2f} > 0.30")
            if d["opener_match"]:
                raise ValueError("opener matches recent story")
            if d["max_end_overlap"] > 0.70:
                raise ValueError(f"ending overlap {d['max_end_overlap']:.2f} > 0.70")
            script["distinctiveness"] = d
            log_warnings(script)
            log(f"Story ok: {script['title']} | 4g={d['max_4g_overlap']:.2f} end={d['max_end_overlap']:.2f}")
            return script
        except Exception as e:
            last = e
            log(f"  failed: {str(e)[:200]}")
            time.sleep(min(2 ** i, 8) + random.random())
    raise RuntimeError(f"Could not get a valid story: {last}")

def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"command failed: {' '.join(cmd[:3])} ...\n{r.stderr[-1500:]}")
    return r.stdout

def mp3_to_wav(src, dst):
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
         "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", str(dst)])

def preset(emotion):
    r, p, v = EMOTION_OFFSETS.get(emotion, EMOTION_OFFSETS["neutral"])
    return (max(-50, min(60, VOICE_RATE + r)), max(-30, min(40, VOICE_PITCH + p)),
            max(-60, min(60, v)))

def smooth(params, prev):
    if prev is None:
        return params
    r, p, v = params
    r = max(prev[0] - MAX_RATE_STEP, min(prev[0] + MAX_RATE_STEP, r))
    p = max(prev[1] - MAX_PITCH_STEP, min(prev[1] + MAX_PITCH_STEP, p))
    return (r, p, v)

async def tts_line(text, voice, params, out_mp3):
    import edge_tts
    rate, pitch, vol = params
    rate = int(round(rate))
    pitch = int(round(pitch))
    vol = int(round(vol))
    last = None
    for attempt in range(4):
        v = 0 if attempt >= 2 else vol
        try:
            com = edge_tts.Communicate(text, voice, rate=f"{rate:+d}%", pitch=f"{pitch:+d}Hz",
                                       volume=f"{v:+d}%", boundary="WordBoundary")
            words, got_audio = [], False
            with open(out_mp3, "wb") as f:
                async for ch in com.stream():
                    if ch["type"] == "audio":
                        f.write(ch["data"])
                        got_audio = True
                    elif ch["type"] == "WordBoundary":
                        words.append((ch["text"], ch["offset"] / 1e7, ch["duration"] / 1e7))
            if not got_audio:
                raise RuntimeError("no audio received")
            return words
        except Exception as e:
            last = e
            log(f"  TTS retry {attempt + 1}: {str(e)[:150]}")
            await asyncio.sleep(2 ** attempt + random.random())
    raise RuntimeError(f"Edge TTS failed: {last}")

async def pick_voice(gender, history):
    last_voice = history[-1].get("voice") if history else None
    pool = list(MALE_VOICES if gender == "male" else FEMALE_VOICES)
    pool = [v for v in pool if v != last_voice] or pool
    try:
        import edge_tts
        available = {v["ShortName"] for v in await edge_tts.list_voices()}
        filtered = [v for v in pool if v in available]
        pool = filtered if filtered else (["en-US-AndrewNeural"] if gender == "male" else ["en-US-AvaNeural"])
    except Exception as e:
        log(f"  could not check voice list ({str(e)[:100]})")
    return random.choice(pool)

def even_words(text, dur):
    ws = [w for w in text.split() if re.search(r"\w", w)]
    step = dur / max(len(ws), 1)
    return [(w, i * step, step * 0.9) for i, w in enumerate(ws)]

def plan_groups(lines):
    if GROUP_MODE == "line":
        return [[i] for i in range(len(lines))]
    groups, cur, words, anchor = [], [], 0, None
    for i, ln in enumerate(lines):
        if ln["emotion"] == "shout":
            if cur:
                groups.append(cur)
            groups.append([i])
            cur, words, anchor = [], 0, None
            continue
        off = EMOTION_OFFSETS.get(ln["emotion"], EMOTION_OFFSETS["neutral"])
        if cur and (abs(off[0] - anchor[0]) > GROUP_RATE_GAP
                    or abs(off[1] - anchor[1]) > GROUP_PITCH_GAP):
            groups.append(cur)
            cur, words = [], 0
        if not cur:
            anchor = off
        cur.append(i)
        words += len(ln["text"].split())
        if ln["pause"] in ("beat", "long") or words >= GROUP_MAX_WORDS:
            groups.append(cur)
            cur, words, anchor = [], 0, None
    if cur:
        groups.append(cur)
    return groups

def trim_silence(data, rate):
    from array import array
    a = array("h")
    a.frombytes(data)
    if sys.byteorder == "big":
        a.byteswap()
    n = len(a)
    first = next((i for i in range(n) if abs(a[i]) > SILENCE_LEVEL), None)
    if first is None:
        return data, 0.0
    last = next(i for i in range(n - 1, -1, -1) if abs(a[i]) > SILENCE_LEVEL)
    start = max(0, first - int(0.02 * rate))
    end = min(n, last + int(0.08 * rate))
    b = a[start:end]
    fade = min(int(0.012 * rate), len(b) // 2)
    for i in range(fade):
        g = i / fade
        b[i] = int(b[i] * g)
        b[len(b) - 1 - i] = int(b[len(b) - 1 - i] * g)
    if sys.byteorder == "big":
        b.byteswap()
    return b.tobytes(), start / rate

def is_emphasis(word):
    letters = re.sub(r"[^A-Za-z]", "", word)
    return len(letters) >= 2 and letters.isupper() and letters != "I"

def tts_safe(text):
    return re.sub(r"[A-Za-z][A-Za-z']*",
                  lambda m: m.group(0).lower() if is_emphasis(m.group(0)) else m.group(0), text)

def quiet_cut(pcm, rate, lo, hi):
    from array import array
    a = array("h")
    a.frombytes(pcm)
    if sys.byteorder == "big":
        a.byteswap()
    n = len(a)
    i0, i1 = max(0, int(lo * rate)), min(n, int(hi * rate))
    mid = min(max(int((lo + hi) / 2 * rate), 0), n)
    if i1 - i0 < 4:
        return mid
    win = max(2, int(0.005 * rate))
    best, best_e = mid, None
    for st in range(i0, max(i0 + 1, i1 - win), max(1, win // 2)):
        e = sum(abs(x) for x in a[st:st + win])
        if best_e is None or e < best_e:
            best_e, best = e, st + win // 2
    return best

async def voice_group(idxs, lines, voice, params, tag):
    glines = [lines[i] for i in idxs]
    toks = [[w for w in l["text"].split() if re.search(r"\w", w)] for l in glines]
    emph = [is_emphasis(w) for t in toks for w in t]
    line_of = [i for i, t in zip(idxs, toks) for _ in t]
    mp3, wav = WORK / f"{tag}.mp3", WORK / f"{tag}.wav"
    words = await tts_line(tts_safe(" ".join(l["text"] for l in glines)), voice, params, mp3)
    mp3_to_wav(mp3, wav)
    with wave.open(str(wav), "rb") as w:
        rate = w.getframerate()
        raw = w.readframes(w.getnframes())
    words = [(t.strip(), s, d) for t, s, d in words if re.search(r"\w", t)]
    matched = len(words) == len(line_of)
    if len(idxs) > 1 and not matched:
        return None, rate
    if not words:
        words = even_words(" ".join(l["text"] for l in glines), len(raw) / 2 / rate)
        matched = len(words) == len(line_of)
    if not matched:
        line_of, emph = [idxs[0]] * len(words), [False] * len(words)
    spans, cur = [], [0]
    for j in range(1, len(idxs)):
        if glines[j - 1]["pause"] == "none":
            cur.append(j)
        else:
            spans.append(cur)
            cur = [j]
    spans.append(cur)
    first_word = []
    for sp in spans:
        k = next((k for k, li in enumerate(line_of) if li == idxs[sp[0]]), None) if matched else 0
        if k is None:
            if len(idxs) > 1:
                return None, rate
            k = 0
        first_word.append(k)
    bounds = [0]
    for si in range(1, len(spans)):
        k = first_word[si]
        if k <= 0:
            return None, rate
        end_prev = words[k - 1][1] + words[k - 1][2]
        bounds.append(quiet_cut(raw, rate, end_prev - 0.03, words[k][1] + 0.03))
    bounds.append(len(raw) // 2)
    segs = []
    for si, sp in enumerate(spans):
        a, b = bounds[si], bounds[si + 1]
        data, lead = trim_silence(raw[a * 2:b * 2], rate)
        k0 = first_word[si]
        k1 = first_word[si + 1] if si + 1 < len(spans) else len(words)
        base = a / rate + lead
        segs.append({"pcm": data, "lines": [idxs[j] for j in sp],
                     "words": [(words[k][0], words[k][1] - base, words[k][2], emph[k], line_of[k])
                               for k in range(k0, k1)]})
    return segs, rate

async def build_audio(script, history):
    WORK.mkdir(exist_ok=True)
    voice = await pick_voice(script["narrator_gender"], history)
    script["_voice"] = voice
    log(f"Narrator voice: {voice} (speed +{VOICE_RATE}%, pitch +{VOICE_PITCH}Hz)")
    lines = script["script"]
    groups = plan_groups(lines)
    all_words, frames, rate, cursor = [], [], 48000, 0.0
    planned_gap_after = set()
    prev, segments = None, []
    for gi, idxs in enumerate(groups):
        glines = [lines[i] for i in idxs]
        emotion = Counter(l["emotion"] for l in glines).most_common(1)[0][0]
        params = preset(emotion)
        if emotion != "shout":
            params = smooth(params, prev)
        prev = None if emotion == "shout" else params
        segs, rate = await voice_group(idxs, lines, voice, params, f"take_{gi}")
        if segs is None:
            segs = []
            for i in idxs:
                one, rate = await voice_group([i], lines, voice, params, f"take_{gi}_{i}")
                segs += one
        segments += segs
    for si, seg in enumerate(segments):
        dur = len(seg["pcm"]) / 2 / rate
        for (t, st, d, em, li) in seg["words"]:
            start = cursor + min(max(0.0, st), dur)
            end = cursor + min(max(0.0, st + d), dur)
            all_words.append({"word": t, "start": start, "end": max(end, start + 0.05),
                              "line": li, "speaker": 0, "emph": em})
        frames.append(seg["pcm"])
        cursor += dur
        if si < len(segments) - 1:
            tag = lines[seg["lines"][-1]]["pause"]
            gap = PAUSES[tag]
            if tag in ("beat", "long"):
                planned_gap_after.add(len(all_words) - 1)
            frames.append(b"\x00" * (int(gap * rate) * 2))
            cursor += gap
    frames.append(b"\x00" * (int(TAIL * rate) * 2))
    cursor += TAIL
    with wave.open(str(WORK / "voiceover.wav"), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(b"".join(frames))
    gaps = [(all_words[i]["start"] - all_words[i - 1]["end"], i)
            for i in range(1, len(all_words)) if (i - 1) not in planned_gap_after]
    worst = max(gaps)[0] if gaps else 0.0
    log(f"Pacing check: longest unplanned gap {worst:.2f}s, {len(planned_gap_after)} planned pause(s)")
    if worst > GAP_FAIL:
        raise RuntimeError(f"dead air {worst:.2f}s (limit {GAP_FAIL}s)")
    return all_words, cursor

ASS_HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Anton,112,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,1,0,1,7,3,2,60,60,640,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
SPEAKER_COLORS = ["&H00FFFF&", "&HFFFF00&", "&HB469FF&"]

def ass_time(sec):
    cs = max(0, int(round(sec * 100)))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"

def make_chunks(words, max_words=3, max_chars=18, max_gap=0.30):
    chunks, cur = [], []
    for w in words:
        if cur:
            gap = w["start"] - cur[-1]["end"]
            chars = sum(len(x["word"]) + 1 for x in cur) + len(w["word"])
            if (len(cur) >= max_words or gap > max_gap or w["line"] != cur[-1]["line"]
                    or chars > max_chars):
                chunks.append(cur)
                cur = []
        cur.append(w)
    if cur:
        chunks.append(cur)
    return chunks

def write_ass(words, path):
    chunks = make_chunks(words)
    lines = [ASS_HEADER]
    for ci, chunk in enumerate(chunks):
        next_start = chunks[ci + 1][0]["start"] if ci + 1 < len(chunks) else None
        color = SPEAKER_COLORS[chunk[0]["speaker"] % len(SPEAKER_COLORS)]
        for wi, w in enumerate(chunk):
            start = w["start"]
            if wi + 1 < len(chunk):
                end = chunk[wi + 1]["start"]
            else:
                end = w["end"] + 0.12
                if next_start is not None:
                    end = min(end, next_start)
            end = max(end, start + 0.06)
            parts = []
            for wj, x in enumerate(chunk):
                txt = x["word"].upper()
                if x.get("emph"):
                    parts.append(f"{{\\c&H0045FF&\\fscx112\\fscy112}}{txt}{{\\c&HFFFFFF&\\fscx100\\fscy100}}")
                else:
                    parts.append(f"{{\\c{color}}}{txt}{{\\c&HFFFFFF&}}" if wj == wi else txt)
            pop = "{\\fscx88\\fscy88\\t(0,90,\\fscx100\\fscy100)}" if wi == 0 else ""
            lines.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Default,,0,0,0,,{pop}{' '.join(parts)}\n")
    Path(path).write_text("".join(lines), encoding="utf-8")

VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}

def local_backgrounds():
    found = []
    for d in MEDIA_DIRS:
        if d.exists():
            found += [p for p in d.iterdir()
                      if p.suffix.lower() in VIDEO_EXTS and p.stat().st_size > 100_000]
    return sorted(found)

def local_music():
    if not MUSIC_DIR.exists():
        return []
    return sorted([p for p in MUSIC_DIR.iterdir()
                   if p.is_file() and p.suffix.lower() in MUSIC_EXTS and p.stat().st_size > 50_000])

def _music_has_audio(p):
    try:
        probe = run(["ffprobe", "-v", "error", "-select_streams", "a:0",
                     "-show_entries", "stream=codec_type", "-of", "json", str(p)])
        info = json.loads(probe)
        return bool(info.get("streams"))
    except Exception as e:
        log(f"  skipping invalid music {p.name}: {str(e)[:100]}")
        return False

def pick_music(history):
    files = local_music()
    if not files:
        return None
    valid = [f for f in files if _music_has_audio(f)]
    if not valid:
        log("  no valid music files after ffprobe check")
        return None
    recent = [h.get("music") for h in history[-3:] if h.get("music")]
    avoid = set(recent)
    fresh = [f for f in valid if f.name not in avoid]
    pool = fresh or valid
    usage = Counter(h.get("music") for h in history[-50:] if h.get("music"))
    pool.sort(key=lambda f: usage.get(f.name, 0))
    min_use = usage.get(pool[0].name, 0)
    tier = [f for f in pool if usage.get(f.name, 0) == min_use]
    return random.choice(tier)

def probe_duration(path):
    try:
        out = run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                   "-show_entries", "stream=codec_type:format=duration", "-of", "json", str(path)])
        info = json.loads(out)
        dur = float(info["format"]["duration"])
        return dur if info.get("streams") and dur > 3 else None
    except Exception:
        return None

def fetch_backgrounds():
    sources = []
    for p in local_backgrounds():
        dur = probe_duration(p)
        if dur:
            sources.append({"id": p.name, "duration": dur, "path": p, "source": "local"})
    if sources:
        log(f"Found {len(sources)} background video(s)")
        return sources
    raise RuntimeError("No background video found in media/ or backgrounds/")

_scene_cache = {}

def scene_boundaries(src):
    key = str(src["path"])
    if key in _scene_cache:
        return _scene_cache[key]
    times = []
    try:
        r = subprocess.run(
            ["ffmpeg", "-hide_banner", "-i", key, "-an", "-vf",
             f"fps=10,scale=320:-2,select='gt(scene,{SCENE_THRESHOLD})',showinfo",
             "-f", "null", "-"],
            capture_output=True, text=True, timeout=300)
        times = [float(t) for t in re.findall(r"pts_time:([0-9.]+)", r.stderr)]
    except Exception:
        pass
    _scene_cache[key] = times
    return times

def snap_start(src, needed):
    room = src["duration"] - needed - 0.2
    if room <= 0.5:
        return 0.0
    starts = [0.0] + [t for t in scene_boundaries(src) if t <= room]
    return random.choice(starts) if len(starts) > 1 else random.uniform(0, room)

def plan_whole(sources, total, recent, recent_pairs):
    plan, covered, prev = [], 0.0, None
    usage = {s["id"]: recent.get(s["id"], 0) for s in sources}
    while covered < total - 0.35:
        remaining = total - covered
        cands = [s for s in sources if s["id"] != prev] or sources

        def rank(s):
            pair_pen = 1 if (prev and frozenset([prev, s["id"]]) in recent_pairs) else 0
            return (pair_pen, usage[s["id"]])

        cands.sort(key=rank)
        best = rank(cands[0])
        tier = [s for s in cands if rank(s) == best]
        src = random.choice(tier)
        if src["duration"] <= remaining:
            start, length = 0.0, src["duration"]
        else:
            start, length = snap_start(src, remaining), remaining
        usage[src["id"]] += 1
        plan.append((src, start, length))
        covered += length
        prev = src["id"]
    return plan

def make_boom(path):
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
         "-f", "lavfi", "-i", "sine=frequency=110:duration=0.8:sample_rate=48000",
         "-f", "lavfi", "-i", "anoisesrc=color=pink:duration=0.8:sample_rate=48000:amplitude=0.6",
         "-filter_complex",
         "[0:a]volume=0.55,afade=t=in:st=0:d=0.03,afade=t=out:st=0.10:d=0.70[lo];"
         "[1:a]lowpass=f=1400,highpass=f=180,volume=0.45,afade=t=in:st=0:d=0.01,"
         "afade=t=out:st=0:d=0.22[hi];"
         "[lo][hi]amix=inputs=2:duration=longest:normalize=0,"
         "aformat=sample_rates=48000:channel_layouts=mono",
         str(path)])

def make_ambience(kind, duration, out_path):
    try:
        if kind == "room":
            run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                 "-f", "lavfi",
                 "-i", f"anoisesrc=color=pink:duration={duration}:sample_rate=48000:amplitude=0.04",
                 "-af", "highpass=f=80,lowpass=f=2000", str(out_path)])
        elif kind == "rain":
            run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                 "-f", "lavfi",
                 "-i", f"anoisesrc=color=white:duration={duration}:sample_rate=48000:amplitude=0.15",
                 "-af", "highpass=f=400,lowpass=f=6000", str(out_path)])
        elif kind == "wind":
            run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                 "-f", "lavfi",
                 "-i", f"anoisesrc=color=brown:duration={duration}:sample_rate=48000:amplitude=0.20",
                 "-af", "highpass=f=60,lowpass=f=1200", str(out_path)])
        else:
            return False
        return out_path.exists() and out_path.stat().st_size > 1000
    except Exception as e:
        log(f"  ambience {kind} failed: {str(e)[:100]}")
        return False

def pick_look(history, script):
    used_grades = [h.get("look", {}).get("grade") for h in history[-6:]]
    grade_pool = [g for g in GRADES if g not in used_grades] or GRADES
    last_amb = history[-1].get("ambience") if history else None
    amb_pool = [a for a in AMBIENCE_POOL if a != last_amb] or AMBIENCE_POOL
    music = pick_music(history)
    look = {
        "grade": random.choice(grade_pool),
        "noise": random.choice([None, "noise=alls=5:allf=t+u"]),
        "vignette": random.choice([None, None, "vignette=PI/6"]),
        "flip": random.random() < 0.35,
        "ambience": random.choice(amb_pool),
        "music": str(music) if music else None,
    }
    return look

def render(sources, duration, hook_end, recent, recent_pairs, look):
    plan = plan_whole(sources, duration, recent, recent_pairs)
    n = len(plan)
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    chains = []

    for i, (src, start, length) in enumerate(plan):
        cmd += ["-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(src["path"])]
        zoom = random.uniform(1.10, 1.18)
        w_in, h_in = int(1080 * zoom), int(1920 * zoom)
        flip = "hflip," if (look["flip"] and random.random() < 0.5) else ""
        dx = random.uniform(-30, 30)
        dy = random.uniform(-30, 30)
        chains.append(
            f"[{i}:v]scale={w_in}:{h_in}:force_original_aspect_ratio=increase,"
            f"crop=1080:1920:x='(iw-1080)/2+{dx:.1f}*sin(2*PI*t/10)':y='(ih-1920)/2+{dy:.1f}*cos(2*PI*t/12)',"
            f"{flip}setsar=1,fps=30,format=yuv420p,setpts=PTS-STARTPTS[v{i}]"
        )

    input_count = n
    cmd += ["-i", str(WORK / "voiceover.wav")]
    voice_idx = input_count
    input_count += 1

    use_sfx = HOOK_SFX
    if use_sfx:
        try:
            make_boom(WORK / "boom.wav")
            cmd += ["-i", str(WORK / "boom.wav")]
            boom_idx = input_count
            input_count += 1
        except Exception:
            use_sfx = False

    use_amb = False
    amb_kind = look.get("ambience", "off")
    if amb_kind != "off":
        amb_path = WORK / f"amb_{amb_kind}.wav"
        if make_ambience(amb_kind, duration + 2, amb_path):
            cmd += ["-i", str(amb_path)]
            amb_idx = input_count
            input_count += 1
            use_amb = True

    music_path = look.get("music")
    music_idx = None
    use_music = False
    if music_path:
        try:
            cmd += ["-stream_loop", "-1", "-i", str(music_path)]
            music_idx = input_count
            input_count += 1
            use_music = True
            log(f"Background music: {Path(music_path).name} "
                f"(volume={MUSIC_VOLUME}, fade_in={MUSIC_FADE_IN}s, fade_out={MUSIC_FADE_OUT}s)")
        except Exception as e:
            log(f"  music input failed: {str(e)[:120]}")
            use_music = False

    joined = "".join(f"[v{i}]" for i in range(n))
    look_parts = []
    if look.get("grade"):
        look_parts.append(look["grade"])
    if look.get("noise"):
        look_parts.append(look["noise"])
    if look.get("vignette"):
        look_parts.append(look["vignette"])
    look_chain = ",".join(look_parts) + ("," if look_parts else "")

    video = (
        f"{joined}concat=n={n}:v=1:a=0,"
        f"{look_chain}"
        f"tpad=stop_mode=clone:stop_duration=2,"
        f"subtitles=work/captions.ass:fontsdir={FONT_DIR}[vout]"
    )

    audio_parts = []
    voice_chain = (f"[{voice_idx}:a]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,"
                   f"volume={HOOK_BOOST}:enable='lt(t,{hook_end:.2f})'")
    audio_parts.append(f"{voice_chain}[vo]")
    mixers = ["[vo]"]
    if use_sfx:
        audio_parts.append(f"[{boom_idx}:a]volume=0.8[bm]")
        mixers.append("[bm]")
    if use_amb:
        audio_parts.append(f"[{amb_idx}:a]volume=0.035[amb]")
        mixers.append("[amb]")
    if use_music:
        fade_out_start = max(MUSIC_FADE_IN + 0.1, duration - MUSIC_FADE_OUT)
        audio_parts.append(
            f"[{music_idx}:a]aresample=48000,"
            f"volume={MUSIC_VOLUME},"
            f"afade=t=in:st=0:d={MUSIC_FADE_IN},"
            f"afade=t=out:st={fade_out_start:.2f}:d={MUSIC_FADE_OUT}[mu]"
        )
        mixers.append("[mu]")
    if len(mixers) > 1:
        audio_parts.append(
            f"{''.join(mixers)}amix=inputs={len(mixers)}:duration=first:normalize=0,"
            f"alimiter=limit=0.93[aout]")
    else:
        audio_parts.append("[vo]alimiter=limit=0.93[aout]")
    audio = ";".join(audio_parts)

    graph = ";".join(chains + [video, audio])
    out = WORK / "final.mp4"
    cmd += ["-filter_complex", graph, "-map", "[vout]", "-map", "[aout]",
            "-t", f"{duration:.2f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
            "-profile:v", "high", "-c:a", "aac", "-b:a", "160k",
            "-movflags", "+faststart", str(out)]
    run(cmd)
    return out, plan

def qa_check(path, expected):
    out = run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height",
               "-show_entries", "format=duration,size", "-of", "json", str(path)])
    info = json.loads(out)
    video = [s for s in info["streams"] if s["codec_type"] == "video"]
    audio = [s for s in info["streams"] if s["codec_type"] == "audio"]
    dur = float(info["format"]["duration"])
    problems = []
    if not video or (video[0]["width"], video[0]["height"]) != (1080, 1920):
        problems.append("video is not 1080x1920")
    if not audio:
        problems.append("no audio track")
    if not MIN_SECONDS <= dur <= MAX_SECONDS:
        problems.append(f"duration {dur:.1f}s outside {MIN_SECONDS}-{MAX_SECONDS}s")
    if abs(dur - expected) > 1.5:
        problems.append(f"duration {dur:.1f}s differs from audio {expected:.1f}s")
    if int(info["format"]["size"]) > 200_000_000:
        problems.append("file too large")
    if problems:
        raise RuntimeError("QA failed: " + "; ".join(problems))
    log(f"QA ok: {dur:.1f}s, {int(info['format']['size']) / 1e6:.1f} MB")

def build_metadata(script, sources=None):
    topical = [h for h in script["hashtags"] if h][:3]
    hashtags = ["Shorts"]
    for h in topical:
        if h.lower() not in [x.lower() for x in hashtags]:
            hashtags.append(h)
    extra = ["Storytime", "DailyStory", "ShortFilm", "MicroDrama",
             "StorytimeShorts", "ShortStory", "Fiction"]
    random.shuffle(extra)
    for h in extra:
        if len(hashtags) >= 5:
            break
        if h.lower() not in [x.lower() for x in hashtags]:
            hashtags.append(h)
    hashtags = hashtags[:5]
    summary = script["summary"] or script["title"]
    vq = (script.get("viewer_question") or "").strip()
    vq_block = f"{vq}\n\n" if vq else ""
    description = (
        f"{summary}\n\n"
        f"{vq_block}"
        f"{' '.join('#' + h for h in hashtags)}\n\n"
        "A new story every day. Subscribe so you do not miss the next one.\n\n"
        "This is a fictional story written with AI and narrated with a synthetic voice. "
        "Any resemblance to real people or places is a coincidence."
    )
    tags, total = [], 0
    for t in script["keywords"] + topical + ["shorts", "life story",
                                             "story time", "emotional story", "ai story"]:
        t = re.sub(r"[<>\"]", "", t).strip()[:30]
        if t and t.lower() not in [x.lower() for x in tags] and total + len(t) + 1 < 400:
            tags.append(t)
            total += len(t) + 1
    return {"title": script["title"], "description": description[:4800], "tags": tags}

def build_fb_caption(script):
    caption = (
        f"{script['title']}\n\n"
        f"{script['summary']}\n\n"
        f"{' '.join('#' + h for h in script['hashtags'][:3])}\n\n"
        "This is a fictional story written with AI and narrated with a synthetic voice."
    )
    return caption[:2000]

def get_youtube():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    creds = Credentials(
        token=None, refresh_token=YT_REFRESH_TOKEN, client_id=YT_CLIENT_ID,
        client_secret=YT_CLIENT_SECRET, token_uri="https://oauth2.googleapis.com/token",
        scopes=["https://www.googleapis.com/auth/youtube.upload"])
    try:
        creds.refresh(Request())
    except Exception as exc:
        raise RuntimeError(
            "YouTube OAuth refresh failed; verify YOUTUBE_REFRESH_TOKEN, CLIENT_ID, "
            "CLIENT_SECRET and youtube.upload scope: " + str(exc)
        ) from exc
    return build("youtube", "v3", credentials=creds, cache_discovery=False)

def upload(youtube, path, meta, scheduled_at=None):
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
    status_block = {
        "privacyStatus": "private" if scheduled_at else PRIVACY,
        "selfDeclaredMadeForKids": False,
        "containsSyntheticMedia": DISCLOSE_SYNTHETIC,
    }
    if scheduled_at:
        status_block["publishAt"] = scheduled_at.replace("Z", ".000Z") if "." not in scheduled_at else scheduled_at
    base = {
        "snippet": {"title": meta["title"], "description": meta["description"], "tags": meta["tags"],
                    "categoryId": "22", "defaultLanguage": "en", "defaultAudioLanguage": "en"},
        "status": status_block,
        "paidProductPlacementDetails": {"hasPaidProductPlacement": False},
    }
    if scheduled_at:
        log(f"Uploading to YouTube (scheduled publishAt={status_block['publishAt']}, privacy=private)")
    else:
        log(f"Uploading to YouTube (containsSyntheticMedia={DISCLOSE_SYNTHETIC}, privacy={PRIVACY})")
    attempts = [
        ("snippet,status,paidProductPlacementDetails", set()),
        ("snippet,status", {"paid"}),
    ]
    if not DISCLOSE_SYNTHETIC:
        attempts.append(("snippet,status", {"paid", "synthetic"}))
    last_error = None
    for parts, drop in attempts:
        body = json.loads(json.dumps(base))
        if "paid" in drop:
            body.pop("paidProductPlacementDetails", None)
        if "synthetic" in drop:
            body["status"].pop("containsSyntheticMedia", None)
        media = MediaFileUpload(str(path), mimetype="video/mp4",
                                chunksize=8 * 1024 * 1024, resumable=True)
        req = youtube.videos().insert(part=parts, body=body, media_body=media)
        try:
            resp = None
            while resp is None:
                _, resp = req.next_chunk(num_retries=5)
            vid = resp["id"]
            try:
                info = youtube.videos().list(part="status,snippet", id=vid).execute()
                items = info.get("items") or []
                if items:
                    st = items[0].get("status", {})
                    log(f"YouTube upload verified: id={vid} privacy={st.get('privacyStatus')} "
                        f"uploadStatus={st.get('uploadStatus')} publishAt={st.get('publishAt')}")
                else:
                    log(f"YouTube upload returned id {vid} but list returned no items")
            except Exception as ve:
                log(f"YouTube verification failed for {vid}: {str(ve)[:200]}")
            return vid
        except HttpError as e:
            last_error = e
            body_text = e.content.decode("utf-8", "ignore")[:300] if e.content else ""
            log(f"YouTube upload HTTP {e.resp.status}: {body_text}")
            if e.resp.status == 400:
                continue
            raise
    raise RuntimeError(f"Upload failed: {last_error}")

def upload_to_facebook(video_path, caption):
    if not FB_PAGE_ACCESS_TOKEN or not FB_PAGE_ID:
        log("Facebook credentials missing. Skipping Facebook upload.")
        return None
    log("Starting Facebook Reels upload...")
    video_size = os.path.getsize(video_path)
    base_url = f"https://graph.facebook.com/{FB_API_VERSION}/{FB_PAGE_ID}/video_reels"
    r = requests.post(base_url, data={"upload_phase": "start"},
                      headers={"Authorization": f"Bearer {FB_PAGE_ACCESS_TOKEN}"}, timeout=60)
    r.raise_for_status()
    res = r.json()
    video_id = res["video_id"]
    upload_url = res["upload_url"]

    with open(video_path, "rb") as f:
        r = requests.post(upload_url, headers={
            "Authorization": f"OAuth {FB_PAGE_ACCESS_TOKEN}",
            "offset": "0",
            "file_size": str(video_size)
        }, data=f, timeout=600)
        if r.content:
            log(f"FB transfer response: {r.text[:200]}")
        r.raise_for_status()

    finish_payload = {
        "upload_phase": "finish",
        "video_id": video_id,
        "video_state": "PUBLISHED",
        "description": caption,
    }
    if DISCLOSE_SYNTHETIC:
        finish_payload["is_ai_generated"] = "true"
    r = requests.post(base_url, data=finish_payload,
                      headers={"Authorization": f"Bearer {FB_PAGE_ACCESS_TOKEN}"}, timeout=60)
    if r.status_code == 400 and DISCLOSE_SYNTHETIC:
        log("  is_ai_generated rejected; retrying without it")
        finish_payload.pop("is_ai_generated", None)
        r = requests.post(base_url, data=finish_payload,
                          headers={"Authorization": f"Bearer {FB_PAGE_ACCESS_TOKEN}"}, timeout=60)
    r.raise_for_status()

    for i in range(10):
        time.sleep(4)
        r = requests.get(
            f"https://graph.facebook.com/{FB_API_VERSION}/{video_id}?fields=status",
            headers={"Authorization": f"Bearer {FB_PAGE_ACCESS_TOKEN}"}, timeout=30)
        if r.ok:
            payload = r.json()
            status = payload.get("status", {}).get("video_status")
            if status in ("ready", "published"):
                log(f"FB status: {status}")
                return video_id
            if status == "error":
                raise RuntimeError(f"FB publish error: {payload}")
    log(f"FB publish status not confirmed after polling for video {video_id}")
    raise RuntimeError(f"Facebook publish status not confirmed after polling for video {video_id}")

def prune_release_assets(env):
    try:
        out = subprocess.run(
            ["gh", "release", "view", FB_RELEASE_TAG, "--repo", REPO, "--json", "assets"],
            capture_output=True, text=True, env=env, check=True, timeout=120).stdout
        names = sorted(a["name"] for a in json.loads(out).get("assets", [])
                       if a.get("name", "").startswith("story_"))
        for name in names[:-FB_ASSET_KEEP] if FB_ASSET_KEEP > 0 else []:
            subprocess.run(["gh", "release", "delete-asset", FB_RELEASE_TAG, name,
                            "--repo", REPO, "--yes"], capture_output=True, text=True,
                           env=env, timeout=60)
            log(f"  removed old release file: {name}")
    except Exception as e:
        log(f"  could not prune release files: {str(e)[:150]}")

def upload_release_asset(video_path):
    if not GH_TOKEN or not REPO:
        raise RuntimeError("GH_TOKEN or GITHUB_REPOSITORY missing")
    WORK.mkdir(exist_ok=True)
    name = f"story_{time.strftime('%Y%m%d_%H%M%S')}.mp4"
    dst = WORK / name
    shutil.copyfile(video_path, dst)
    env = dict(os.environ, GH_TOKEN=GH_TOKEN)
    view = subprocess.run(["gh", "release", "view", FB_RELEASE_TAG, "--repo", REPO],
                          capture_output=True, text=True, env=env, timeout=120)
    if view.returncode != 0:
        subprocess.run(["gh", "release", "create", FB_RELEASE_TAG, "--repo", REPO,
                        "--title", "Facebook uploads",
                        "--notes", "Videos queued for Facebook through Zapier. Old files are removed automatically."],
                       check=True, env=env, timeout=120)
    subprocess.run(["gh", "release", "upload", FB_RELEASE_TAG, str(dst),
                    "--repo", REPO, "--clobber"], check=True, env=env, timeout=180)
    prune_release_assets(env)
    url = f"https://github.com/{REPO}/releases/download/{FB_RELEASE_TAG}/{name}"
    log(f"Release file URL: {url} ({dst.stat().st_size / 1e6:.1f} MB, full quality)")
    return url

FEED_FIELDS = ("title", "link", "guid", "pubDate", "description")

def _load_slots():
    try:
        data = json.loads(SCHEDULE_SLOTS_PATH.read_text())
        if isinstance(data, list):
            return data
    except Exception:
        pass
    return []

def _save_slots(slots):
    SCHEDULE_SLOTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SCHEDULE_SLOTS_PATH.write_text(json.dumps(slots[-200:], indent=1))

def _slot_key(dt_utc):
    return dt_utc.strftime("%Y-%m-%dT%H:%M:00Z")

def _next_free_slot(now_utc=None):
    now = now_utc or datetime.now(timezone.utc)
    slots = _load_slots()
    used = {s.get("slot") for s in slots if s.get("slot")}
    if len(slots) >= SCHEDULE_MAX_PENDING:
        fallback = (now + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
        key = _slot_key(fallback)
        log(f"  schedule queue full ({len(slots)}); using fallback {key}")
        return key
    start_day = (now + timedelta(days=SCHEDULE_BUFFER_DAYS)).date()
    for offset_days in range(0, 60):
        day = start_day + timedelta(days=offset_days)
        for pht_hour in SCHEDULE_SLOTS_PHT:
            utc_hour = pht_hour - 8
            utc_day = day
            if utc_hour < 0:
                utc_hour += 24
                utc_day = day - timedelta(days=1)
            slot_dt = datetime(utc_day.year, utc_day.month, utc_day.day,
                               utc_hour, 0, 0, tzinfo=timezone.utc)
            key = _slot_key(slot_dt)
            if key not in used and slot_dt > now:
                log(f"  next free slot {key} ({pht_hour:02d}:00 PHT, buffer {SCHEDULE_BUFFER_DAYS}d)")
                return key
    fallback = (now + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
    key = _slot_key(fallback)
    log(f"  WARNING: no free slot in 60 days; fallback {key}")
    return key

def _record_slot(key, title):
    slots = _load_slots()
    if any(s.get("slot") == key for s in slots):
        return
    slots.append({"slot": key, "title": (title or "")[:120],
                  "created": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:00Z")})
    _save_slots(slots)
    log(f"  recorded schedule slot {key}")

def _rss_pubdate(slot_key):
    try:
        dt = datetime.strptime(slot_key, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        return dt.strftime("%a, %d %b %Y %H:%M:%S GMT")
    except Exception:
        return time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime())

def update_rss_feed(video_url, caption, title, scheduled_at=None):
    FEED_PATH.parent.mkdir(parents=True, exist_ok=True)
    items = []
    try:
        for it in ET.parse(FEED_PATH).getroot().iter("item"):
            d = {k: (it.findtext(k) or "") for k in FEED_FIELDS}
            if d["guid"] and not d["guid"].startswith("sample-"):
                items.append(d)
    except Exception:
        pass
    pub_date_str = _rss_pubdate(scheduled_at) if scheduled_at else time.strftime("%a, %d %b %Y %H:%M:%S GMT", time.gmtime())
    items.insert(0, {
        "title": (title or "New story")[:120],
        "link": video_url,
        "guid": video_url,
        "pubDate": pub_date_str,
        "description": caption or "",
    })
    items = items[:max(1, FB_FEED_KEEP)]

    rss = ET.Element("rss", version="2.0")
    channel = ET.SubElement(rss, "channel")
    for tag, text in (("title", "Shorts Factory FB Feed"),
                      ("link", f"https://github.com/{REPO}" if REPO else "https://github.com"),
                      ("description", "Latest videos for Facebook")):
        ET.SubElement(channel, tag).text = text
    for d in items:
        item = ET.SubElement(channel, "item")
        for k in FEED_FIELDS:
            e = ET.SubElement(item, k)
            e.text = d[k]
            if k == "guid":
                e.set("isPermaLink", "false")
    ET.indent(rss)
    ET.ElementTree(rss).write(FEED_PATH, encoding="utf-8", xml_declaration=True)
    log(f"RSS feed updated: {len(items)} item(s) in {FEED_PATH} (pubDate={pub_date_str})")

def publish_facebook(final, script, meta, total, scheduled_at=None):
    if not (FB_RSS_ENABLED or (FB_PAGE_ACCESS_TOKEN and FB_PAGE_ID)):
        log("Facebook is not configured. Skipping Facebook.")
        return None
    actual = probe_duration(final) or total
    if actual > FB_MAX_SECONDS:
        log(f"Duration {actual:.1f}s > Facebook limit {FB_MAX_SECONDS}s. Skipping FB.")
        return None
    caption = build_fb_caption(script)
    if FB_RSS_ENABLED:
        url = upload_release_asset(final)
        update_rss_feed(url, caption, meta["title"], scheduled_at=scheduled_at)
        return ("rss", url, scheduled_at)
    fb_id = upload_to_facebook(final, caption)
    return ("direct", fb_id, None) if fb_id else None

def check_settings(dry_run):
    missing = []
    if not (GEMINI_API_KEY or GROQ_API_KEY):
        missing.append("GEMINI_API_KEY or GROQ_API_KEY")
    if not local_backgrounds():
        missing.append("background videos in media/ or backgrounds/")
    if not dry_run and not FB_ONLY:
        for name, val in (("YOUTUBE_CLIENT_ID", YT_CLIENT_ID),
                          ("YOUTUBE_CLIENT_SECRET", YT_CLIENT_SECRET),
                          ("YOUTUBE_REFRESH_TOKEN", YT_REFRESH_TOKEN)):
            if not val:
                missing.append(name)
    if not dry_run and PRIVACY not in ("private", "unlisted", "public"):
        missing.append("PRIVACY")
    if not dry_run and FB_RSS_ENABLED and not (GH_TOKEN and REPO):
        missing.append("GH_TOKEN and GITHUB_REPOSITORY for Facebook RSS route")
    if not dry_run and FB_ONLY and not (FB_RSS_ENABLED or (FB_PAGE_ID and FB_PAGE_ACCESS_TOKEN)):
        missing.append("Facebook route: configure FB_RSS_ENABLED or FB_PAGE_ID + FB_PAGE_ACCESS_TOKEN")
    if missing:
        raise RuntimeError("Missing settings: " + "; ".join(missing))

def main():
    dry_run = DRY_RUN or PAUSE_UPLOADS
    if PAUSE_UPLOADS and not DRY_RUN:
        log("PAUSE_UPLOADS is set. Running in DRY_RUN mode.")
    if dry_run:
        log("PREVIEW MODE: render only; publishing, schedule allocation, and history updates are disabled.")
    check_settings(dry_run)
    WORK.mkdir(exist_ok=True)
    fb_route = ("zapier-rss" if FB_RSS_ENABLED else
                "direct-api" if (FB_PAGE_ACCESS_TOKEN and FB_PAGE_ID) else "off")
    log(f"DISCLOSE_SYNTHETIC={DISCLOSE_SYNTHETIC} | Facebook route: {fb_route}")
    log(f"Models: Gemini={GEMINI_MODELS} | Groq={GROQ_MODELS}")
    log(f"Scheduling: enabled={SCHEDULE_ENABLED} buffer={SCHEDULE_BUFFER_DAYS}d slots_pht={SCHEDULE_SLOTS_PHT}")
    log(f"Music: dir={MUSIC_DIR} volume={MUSIC_VOLUME} files={len(local_music())}")
    if not GROQ_API_KEY:
        log("WARNING: GROQ_API_KEY is blank; Gemini outage has no independent fallback.")
    if not dry_run and FB_RSS_ENABLED and not (GH_TOKEN and REPO):
        log("WARNING: FB_RSS_ENABLED is on but GH_TOKEN / GITHUB_REPOSITORY is missing.")

    history = load_history()
    today = time.strftime("%Y-%m-%d")
    today_count = sum(1 for h in history if h.get("date") == today)
    if not dry_run and today_count >= MAX_UPLOADS_PER_DAY:
        log(f"Daily cap reached: {today_count}/{MAX_UPLOADS_PER_DAY}. Skipping.")
        return

    try:
        script = get_script(history)
    except Exception as e:
        log(f"No valid script after retries: {e}")
        if not dry_run:
            log_skip(f"script generation failed: {str(e)[:100]}")
        raise RuntimeError("Story generation failed; no upload was made") from e

    words, total = asyncio.run(build_audio(script, history))
    write_ass(words, WORK / "captions.ass")
    hook_end = max([w["end"] for w in words if w["line"] == 0] or [2.5]) + 0.25

    sources = fetch_backgrounds()
    recent = Counter(n for h in history[-20:] for n in h.get("backgrounds", []))
    recent_pairs = set()
    for h in history[-10:]:
        for p in h.get("clip_pairs", []):
            recent_pairs.add(frozenset(p))

    look = pick_look(history, script)
    final, plan = render(sources, total, hook_end, recent, recent_pairs, look)
    qa_check(final, total)

    meta = build_metadata(script, sources)
    (WORK / "metadata.json").write_text(json.dumps(meta, indent=1))
    log(f"Title: {meta['title']}")

    if dry_run:
        log(f"PREVIEW READY: {final} (no upload, schedule allocation, or history update).")
        return

    scheduled_at = _next_free_slot() if SCHEDULE_ENABLED else None

    if FB_ONLY:
        log("FB_ONLY mode: sending to Facebook only")
        result = publish_facebook(final, script, meta, total, scheduled_at=scheduled_at)
        if not result:
            raise RuntimeError("FB_ONLY requested but Facebook publication returned no result")
        kind, ref, sched = result
        if sched:
            _record_slot(sched, script["title"])
        log(f"Facebook test result: {kind}={ref} scheduled_at={sched}")
        return

    video_id = upload(get_youtube(), final, meta, scheduled_at=scheduled_at)
    if scheduled_at:
        _record_slot(scheduled_at, script["title"])
        log(f"Uploaded to YouTube (scheduled): https://youtube.com/shorts/{video_id} | publishAt={scheduled_at}")
    else:
        log(f"Uploaded to YouTube: https://youtube.com/shorts/{video_id}")

    dna = script.get("dna", {})
    entry = {
        "date": today,
        "title": script["title"],
        "genre": dna.get("genre"),
        "setting": dna.get("setting"),
        "format": dna.get("format"),
        "twist": dna.get("twist"),
        "perspective": dna.get("perspective", "")[:30],
        "dna": {k: v for k, v in dna.items() if k not in ("target_words", "pov", "listener")},
        "slop_score": script.get("slop_score"),
        "slop_categories": script.get("slop_categories", {}),
        "viewer_question": script.get("viewer_question", ""),
        "plan": script.get("plan", {}),
        "backgrounds": sorted({s["id"] for s, _, _ in plan if s.get("source") == "local"}),
        "clip_pairs": [sorted([plan[i][0]["id"], plan[i + 1][0]["id"]])
                       for i in range(len(plan) - 1)],
        "voice": script.get("_voice"),
        "ambience": look.get("ambience"),
        "music": Path(look["music"]).name if look.get("music") else None,
        "look": {k: look.get(k) for k in ("grade", "noise", "vignette", "flip")},
        "line_count": len(script["script"]),
        "opener_3w": " ".join(script["script"][0]["text"].lower().split()[:3]),
        "end_line": script["script"][-1]["text"],
        "script_preview": " ".join(l["text"] for l in script["script"][:3])[:300],
        "script_text": normalize_script_text(script),
        "distinctiveness": script.get("distinctiveness", {}),
        "youtube_id": video_id,
        "scheduled_at": scheduled_at,
        "disclosed": DISCLOSE_SYNTHETIC,
    }
    history.append(entry)
    save_history(history)

    try:
        result = publish_facebook(final, script, meta, total, scheduled_at=scheduled_at)
        if not result:
            if FB_RSS_ENABLED or FB_ONLY:
                raise RuntimeError("Facebook route returned no publication result")
            log("Facebook skipped (no result)")
        else:
            kind, ref, sched = result
            history[-1]["facebook_id" if kind == "direct" else "facebook_feed_url"] = ref
            if sched:
                history[-1]["scheduled_at"] = sched
            save_history(history)
            if sched:
                log(f"Facebook ({kind}): {ref} | scheduled at {sched}")
            else:
                log(f"Facebook ({kind}): {ref}")
    except Exception as e:
        log(f"Facebook publishing failed (YouTube unaffected): {e}")
        if FB_RSS_ENABLED or FB_ONLY:
            raise

import story_engine; story_engine.install(sys.modules[__name__])

if __name__ == "__main__":
    DRY_RUN = DRY_RUN or "--dry-run" in sys.argv[1:]
    try:
        main()
    except Exception as exc:
        print(f"\nERROR: {exc}", file=sys.stderr)
        sys.exit(1)
