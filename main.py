
"""Daily media task v4 (smooth narration).

story -> editor polish -> fast, pitched voice (loud hook) -> word captions
      -> background made of WHOLE clips (never cut mid-moment) with hook impact sound -> upload.

Everything is tunable with GitHub Variables (Settings > Secrets and variables > Actions > Variables):
  VOICE_RATE   speed boost in percent   (default 12)   e.g. 8 = slightly faster, 20 = much faster
  VOICE_PITCH  pitch shift in Hz        (default 4)    e.g. 0 = normal, 8 = clearly higher
  HOOK_SFX     true/false: impact sound under the first line (default true)
  PAUSE_SCALE  breath length multiplier (default 1.0)  e.g. 1.3 = longer breaths, 0.8 = tighter
"""
import asyncio
import json
import os
import random
import re
import subprocess
import sys
import time
import wave
from collections import Counter
from pathlib import Path

import requests


# ------------------------------------------------------------------ settings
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
PEXELS_API_KEY = os.getenv("PEXELS_API_KEY", "")
YT_CLIENT_ID = os.getenv("YOUTUBE_CLIENT_ID", "")
YT_CLIENT_SECRET = os.getenv("YOUTUBE_CLIENT_SECRET", "")
YT_REFRESH_TOKEN = os.getenv("YOUTUBE_REFRESH_TOKEN", "")

GEMINI_MODELS = [os.getenv("GEMINI_MODEL")] if os.getenv("GEMINI_MODEL") else [
    "gemini-flash-latest", "gemini-2.5-flash"]
GROQ_MODELS = [os.getenv("GROQ_MODEL")] if os.getenv("GROQ_MODEL") else [
    "llama-3.3-70b-versatile", "openai/gpt-oss-120b"]

PRIVACY = (os.getenv("PRIVACY") or "private").strip().lower()
DRY_RUN = (os.getenv("DRY_RUN") or "false").strip().lower() == "true"
DISCLOSE_SYNTHETIC = env_bool("DISCLOSE_SYNTHETIC", True)

VOICE_RATE = env_int("VOICE_RATE", 12)      # percent faster than normal
VOICE_PITCH = env_int("VOICE_PITCH", 4)     # Hz higher than normal
SCENE_THRESHOLD = env_float("SCENE_THRESHOLD", 0.4)   # how big a picture change counts as a clip join
HOOK_SFX = env_bool("HOOK_SFX", True)
HOOK_BOOST = 1.4                            # extra loudness on the first line (1.4 = about +3 dB)

WORK = Path("work")
STATE = Path("state/history.json")
MEDIA_DIR = Path("media")
FONT_DIR = "fonts"
TAIL = 0.40
MIN_WORDS, MAX_WORDS = 90, 210
MIN_SECONDS, MAX_SECONDS = 15.0, 175.0      # YouTube Shorts allow up to 3 minutes

# Pacing. Each line carries a "pause" (the silence AFTER it). Values in seconds.
PAUSE_SCALE = env_float("PAUSE_SCALE", 1.0)   # 1.0 = normal, 1.3 = longer breaths, 0.8 = tighter
PAUSES = {k: v * PAUSE_SCALE for k, v in {"none": 0.10, "short": 0.32, "beat": 0.70, "long": 1.20}.items()}
GROUP_SPLIT_WORDS = 25      # close a beat-group at its next natural break once it has this many words
GROUP_MAX_WORDS = 60        # never voice more than this many words in one request
MAX_RATE_STEP = 10          # neighbouring beats may change speed by at most this many percent
MAX_PITCH_STEP = 4          # ...and pitch by at most this many Hz
SILENCE_LEVEL = 250         # samples quieter than this (about -42 dB) count as silence
GAP_WARN, GAP_FAIL = 0.6, 1.2   # seconds of unplanned silence between words: warn, then fail


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


# ------------------------------------------------------------------ story DNA
GENRES = [
    "creepy town lore", "unwritten town rules", "paranormal horror", "unsettling mystery",
    "liminal space that is slightly wrong", "cursed object", "doppelganger", "strange neighbor",
    "night shift horror", "abandoned place", "haunted house rules", "something wrong with the family",
    "missing person mystery", "found voicemail or recording", "strange late-night radio broadcast",
    "rural folk horror", "urban legend with a rule", "a building with rooms that should not exist",
    "sleep paralysis entity", "time loop", "something almost human", "lost at sea",
    "forest entity", "elevator to a floor that should not exist", "motel at the edge of the highway",
    "park ranger warnings", "hospital night shift", "lighthouse keeper", "village festival with a dark tradition",
    "thrift store find", "text from an unknown number", "mirror that is slightly off",
    "dream that leaks into reality", "the new coworker who knows too much",
    "provincial superstitions told by a grandparent (original, respectful)",
    "a road that loops back", "an app or device that knows too much", "a camping trip rule",
]
SETTINGS = [
    "a small town where everyone follows strange rules", "a night shift at a lonely gas station",
    "an apartment building with one floor too many", "a quiet forest campsite",
    "an empty school at night", "a new house with a locked room",
    "a road trip through a town missing from the map", "a hotel with one rule for guests",
    "a grandmother's house with unwritten rules", "a night bus that never stops",
    "a 24-hour convenience store at 3 a.m.", "a rented cabin by a frozen lake",
    "a hospital wing that is closed at night", "an old cinema that still plays at midnight",
    "a seaside village where nobody swims", "a mountain pass with a roadside shrine",
    "a parking garage with one level that is never on the map", "a farmhouse in the middle of a cornfield",
    "a hostel with a room nobody books", "a call center on the night shift",
    "a quiet suburb where every house has the same porch light", "a ferry crossing at dawn",
    "a library that is open after closing time", "a mining town with a sealed tunnel",
]
HOOK_STYLES = [
    "A shouted warning: \"Never <a specific, strange action> in <a made-up town name>!\"",
    "A rule that sounds absurd: \"Rule number one: <a specific, strange rule>.\"",
    "A note found at home: \"I found a note taped inside my door. It said <a short, specific message>.\"",
    "A command: \"Do NOT <a specific action> if you hear <a specific sound>!\"",
    "A calm, normal sentence that is quietly wrong, with one detail that does not fit.",
    "A confession: \"I have worked here for six years and I have never once <a strange, specific thing>.\"",
    "A countdown or time: \"At 3:07 every night, <a specific, wrong event>.\"",
    "A direct warning to the viewer: \"If you ever see <a specific thing>, leave. Right now.\"",
    "A contradiction: \"Everyone in town says <a comforting claim>. Everyone is lying.\"",
    "A sensory shock: \"The first thing I noticed was the smell of <a specific, wrong smell>.\"",
]
TWISTS = [
    "the narrator realizes they have already broken the last rule",
    "the narrator is the thing the rules are meant to keep out",
    "the helpful neighbor is the real threat",
    "the narrator has been here before and forgot",
    "the rules were written by the narrator",
    "the final rule is revealed to be a lie",
    "the town was never empty; it was waiting",
    "something has been copying the narrator's voice",
    "the warning was meant for the narrator all along",
    "the narrator hears their own voice answer from the other room",
    "the thing they were hiding from has been inside the whole time",
    "the narrator is not the first person to tell this story, and the last teller vanished",
    "the safe place is the one place the rules never mention",
    "the viewer is now part of the rule",
]
ENDINGS = [
    "a chilling last line that echoes the first line so the story loops",
    "an unanswered question that points at the viewer",
    "a quiet instruction to the viewer",
    "an abrupt stop mid-thought",
    "a calm sentence that reveals everything just before cutting off",
]
FORMATS = [
    "a list of rules the narrator was given",
    "a warning spoken directly to the viewer",
    "a confession",
    "a last journal entry read aloud",
    "a recording or voicemail the narrator is replaying",
    "events told in present tense as they happen",
    "a cautionary tale: do not do what I did",
]
EMOTIONS = ["neutral", "nervous", "sad", "shocked", "whisper", "ominous", "shout"]
OK_LABELS = {"rule", "rules", "note", "warning", "sign", "update", "reminder", "remember", "important",
             "caution", "tip", "fact", "day", "night", "step", "number", "last", "first", "second", "third"}

# (rate offset %, pitch offset Hz, volume %), added on top of VOICE_RATE and VOICE_PITCH.
# Edge TTS cannot act. It can only change speed, pitch and loudness, so these are small and safe.
EMOTION_OFFSETS = {
    "neutral": (0, 0, 0),
    "angry": (4, -2, 12),
    "nervous": (6, 3, 0),
    "sad": (-10, -4, -5),
    "shocked": (3, 6, 10),
    "happy": (4, 3, 4),
    "whisper": (-6, -1, -25),
    "ominous": (-6, -4, 0),
    "shout": (4, 8, 25),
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
    r"(little did i know|shivers? (ran )?down|chill (ran|went) down|blood ran cold|heart (was )?pound|"
    r"heart skipped|dark and stormy|never believed in ghosts|to this day|pitch[- ]black|"
    r"sent a chill|my blood froze|a sense of dread)", re.I)
BAD_OPENERS = re.compile(r"^(hey|hi|hello|welcome|so|okay|ok|alright|have you ever|let me tell you|this is a story)\b", re.I)

PEXELS_QUERIES = ["satisfying", "kinetic sand", "slime", "soap cutting", "paint mixing",
                  "marble run", "dominoes", "ink in water", "colorful abstract", "sand art",
                  "liquid pouring", "hydraulic press"]


# ------------------------------------------------------------------ history
def load_history():
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return []


def save_history(history):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(history[-300:], indent=1))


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
    """Random choice that avoids anything used in the last few runs (keeps the channel varied)."""
    fresh = [p for p in pool if p not in recent]
    return random.choice(fresh or pool)


# ------------------------------------------------------------------ 1. script
def build_prompt(recent_titles, history):
    dna = {
        "genre": pick_fresh(GENRES, [h.get("genre") for h in history][-10:]),
        "setting": pick_fresh(SETTINGS, [h.get("setting") for h in history][-8:]),
        "format": pick_fresh(FORMATS, [h.get("format") for h in history][-3:]),
        "hook": random.choice(HOOK_STYLES),
        "twist": pick_fresh(TWISTS, [h.get("twist") for h in history][-6:]),
        "ending": random.choice(ENDINGS),
    }
    avoid = "; ".join(recent_titles[-15:]) or "none yet"
    prompt = f"""You are an elite horror storyteller who writes for YouTube Shorts. ONE narrator reads your story aloud, fast, over a satisfying background video. It must hook in the first second and never let go. Write ONE original fictional story.

THIS STORY'S DNA
- Genre: {dna['genre']}
- Setting: {dna['setting']}
- Story format: {dna['format']}
- Hook pattern: {dna['hook']}
- Twist: {dna['twist']}
- Ending: {dna['ending']}
- Do NOT reuse the topic, names or ideas of these recent titles: {avoid}

THE NARRATOR
One person, first person (I, me, my). The narrator may say "you" to warn the viewer. No other speakers, no back-and-forth dialogue, no "Name:" before lines. A short quoted phrase inside a line is fine.

THE HOOK (line 1) is the most important line
- It is spoken LOUD and sharp, like a warning being shouted. A stranger must stop scrolling within 2 seconds.
- 6 to 14 words. One complete, specific, slightly wrong statement or command. Concrete nouns, no vague words.
- It opens a question the viewer needs answered (why? what happens if I do?).
- Never start with a greeting, "so", "okay", "let me tell you", "this is a story" or "have you ever". Never end line 1 with "...".

STRUCTURE (125 to 155 words in total, 8 to 12 lines)
1. HOOK (line 1).
2. GROUNDING (lines 2 to 3): who and where, with one vivid, specific detail. Move fast.
3. ESCALATION (lines 4 to 8): every line or two adds a NEW and more disturbing detail. Use the rule of three: normal, weird, wrong. Never repeat an earlier beat.
4. TURN (lines 9 to 10): a realization that reframes everything before it.
5. TWIST and LAST LINE (final 1 to 2 lines): deliver the twist, then end with the ending style above. When possible the last line echoes the hook, so the Short loops back into its first line on replay.

WRITING CRAFT
- Written to be HEARD at speed. Natural spoken English with contractions. Short sentences, commas for small breaths, no tongue-twisters.
- Be specific. Exact times (3:07 a.m.), numbers, objects, sounds, smells, textures. Specific beats generic every time.
- Show, do not tell. Never write "I was scared" or "it was creepy". Show what the narrator sees, hears and does.
- Imply, do not explain. Keep the most frightening thing half-seen. Never explain the twist.
- Keep one consistent tense. Do not start more than two lines in a row with the same word.
- Banned cliches: "little did I know", "suddenly", "shivers down my spine", "blood ran cold", "heart pounded", "dark and stormy night", "I never believed in ghosts", "to this day", "pitch black", "sent a chill".

LINES, PAUSES AND ENDINGS (this controls how the narrator sounds, so follow it exactly)
- Write by THOUGHT, not by sentence. One line is one complete thought of 1 to 3 short sentences said in one breath, 6 to 22 words. Example: "Don't walk through that door, because something is waiting inside." is ONE line, not two. Start a new line only when the story changes beat.
- Every line has a "pause", the silence AFTER it: "none" (the thought runs straight into the next line), "short" (the default), "beat" (a dramatic breath, at most 3 in the story), "long" (a heavy silence, at most 1, only right before the twist or the punchline).
- Line endings: a line that continues into the next ends with a comma, a dash or "...". Use "..." at most once in the whole story. Only a line that closes a beat ends with a period. No more than a third of the lines end in a period. Use "?" for a real question.
- Expressive marks, used rarely: "!" at most once per three lines; ALL-CAPS for at most 2 words in the whole story, only on the one word that carries the meaning; a dash for a sharp interruption. Never write stage directions such as [whisper] or (softly).

SAFETY
Original story only: no real people, real brands or real news events. Safe for general audiences: no sexual content, no children or minors in danger, no graphic violence or gore, no self-harm, no drugs, no hate. The fear comes from atmosphere and the unknown.

DELIVERY AND METADATA
- narrator_gender must be exactly "male" or "female".
- Each line has an emotion, one of: {', '.join(EMOTIONS)}. Line 1 MUST be "shout". Use "nervous" for escalation, "whisper" for the creepiest reveal, "ominous" for the turn, "shocked" for the twist. Never use "shout" after line 1 more than once.
- title: honest and intriguing, max 70 characters, no emoji, no hashtags, no ALL CAPS.
- summary: 2 natural sentences, max 250 characters, mention the genre and the main situation, do not reveal the twist.
- hashtags: exactly 3 topical single words (no # symbol).
- keywords: 5 to 8 short search phrases people might type to find this story.

Output ONLY a JSON object, no markdown, in this exact shape:
{{"title": "...", "summary": "...", "hashtags": ["a","b","c"], "keywords": ["..."], "narrator_gender": "male",
 "script": [{{"text": "...", "emotion": "shout", "pause": "short"}}]}}"""
    return prompt, dna


def build_editor_prompt(draft):
    return f"""You are a ruthless script editor for viral horror YouTube Shorts. Improve the DRAFT below and return the improved version.

EDIT GOALS, in this order
1. Make the hook (line 1) sharper, louder and more specific. 6 to 14 words. It must make a stranger stop scrolling. It must not be a greeting or start with "so", "okay" or "have you ever".
2. Cut filler. Delete any line that does not add a NEW unsettling detail or move the story forward.
3. Replace generic words (scary, creepy, weird, strange, thing) with concrete, specific details (times, numbers, sounds, smells, objects).
4. Show, do not tell. Replace any statement of fear with what the narrator sees, hears or does.
5. Every line is ONE complete thought of 6 to 22 words, said in one breath. Merge two short lines that are really one thought. Keep each line's "pause" (none, short, beat, long: at most 3 beats and 1 long). Continuing lines end with a comma, dash or "...". Only a line that closes a beat ends with a period.
6. Make the last line land hard. Where possible it echoes the hook so the Short loops.
7. Keep the core idea and twist. Keep one narrator, the same safety rules (no gore, no sexual content, no minors in danger, no self-harm), 125 to 155 words, 8 to 12 lines.
8. Do not use these cliches: "little did I know", "suddenly", "shivers down my spine", "blood ran cold", "heart pounded", "to this day", "pitch black".

Keep line 1's emotion as "shout". Other emotions must be one of: {', '.join(EMOTIONS)}.
Return ONLY the improved JSON object in exactly the same shape as the draft. No markdown.

DRAFT:
{json.dumps(draft, ensure_ascii=False)}"""


def extract_json(text):
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    try:
        return json.loads(text)
    except Exception:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise ValueError("no JSON found in model output")
        return json.loads(m.group(0))


def clean_text(t):
    t = re.sub(r"\[[^\]]{0,40}\]", " ", str(t))                # [whisper], [sfx: ...] are never spoken
    t = re.sub(r"[\U00010000-\U0010ffff]", "", t)
    t = re.sub(r"[*_#`~<>{}\\|\[\]]", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return re.sub(r"\s+([.,!?;:])", r"\1", t)              # no stray space left where a marker was removed


def polish_delivery(lines):
    """Automatic fixes so the narrator flows. Pauses, shouts and CAPS stay rare, and a thought
    that continues never ends in a full stop (which would make the voice drop and fade)."""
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
        return m.group(0) if caps <= 2 else m.group(0).lower()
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
            raise ValueError("line starts with a speaker label (must be one narrator)")
        pause = str(ln.get("pause", "short")).lower()
        lines.append({"text": text, "emotion": emo if emo in EMOTIONS else "neutral",
                      "pause": pause if pause in PAUSES else "short"})
    if not 8 <= len(lines) <= 20:
        raise ValueError("line count out of range")
    hook = lines[0]["text"]
    if hook.endswith("...") and len(hook.split()) <= 8:
        raise ValueError("hook line left unfinished")
    if BAD_OPENERS.match(hook):
        raise ValueError("weak hook (greeting or filler opener)")
    if len(hook.split()) > 16:
        raise ValueError("hook is too long")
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
        raise ValueError("too similar to a recent title")
    # The hook is always shouted. Extra shouts later are limited to one.
    lines[0]["emotion"] = "shout"
    seen_extra = False
    for l in lines[1:]:
        if l["emotion"] == "shout":
            if seen_extra:
                l["emotion"] = "shocked"
            seen_extra = True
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


def call_gemini(prompt, model):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {"contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 1.0}}
    r = requests.post(url, headers={"x-goog-api-key": GEMINI_API_KEY}, json=body, timeout=90)
    r.raise_for_status()
    parts = r.json()["candidates"][0]["content"]["parts"]
    return "".join(p.get("text", "") for p in parts if not p.get("thought"))


def call_groq(prompt, model):
    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {"Authorization": f"Bearer {GROQ_API_KEY}"}
    body = {"model": model, "temperature": 1.0,
            "messages": [{"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"}}
    r = requests.post(url, headers=headers, json=body, timeout=90)
    if r.status_code == 400:
        body.pop("response_format")
        r = requests.post(url, headers=headers, json=body, timeout=90)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


def call_llm(provider, model, prompt):
    return call_gemini(prompt, model) if provider == "gemini" else call_groq(prompt, model)


def polish_script(draft, provider, model, recent):
    """Second pass: an 'editor' rewrites the draft. If the edit is invalid we keep the draft."""
    try:
        log("Editor pass: sharpening hook and cutting filler")
        raw = call_llm(provider, model, build_editor_prompt(draft))
        better = validate_script(extract_json(raw), recent)
        log(f"Editor pass ok. Hook: {better['script'][0]['text']}")
        return better
    except Exception as e:  # noqa: BLE001
        log(f"  editor pass skipped, keeping first draft ({str(e)[:150]})")
        return draft


def get_script(history):
    recent = [h.get("title", "") for h in history][-40:]
    attempts = []
    if GEMINI_API_KEY:
        attempts += [("gemini", m) for m in GEMINI_MODELS]
    if GROQ_API_KEY:
        attempts += [("groq", m) for m in GROQ_MODELS]
    if not attempts:
        raise RuntimeError("Add GEMINI_API_KEY or GROQ_API_KEY to your GitHub Secrets.")
    last = None
    for i in range(7):
        provider, model = attempts[i % len(attempts)]
        try:
            log(f"Writing story with {provider} / {model} (try {i + 1})")
            prompt, dna = build_prompt(recent, history)
            log(f"  genre: {dna['genre']} | setting: {dna['setting']}")
            draft = validate_script(extract_json(call_llm(provider, model, prompt)), recent)
            script = polish_script(draft, provider, model, recent)
            script["dna"] = dna
            log(f"Story ok: {script['title']}")
            return script
        except Exception as e:  # noqa: BLE001
            last = e
            log(f"  failed: {str(e)[:200]}")
            time.sleep(min(2 ** i, 20) + random.random())
    raise RuntimeError(f"Could not get a valid story: {last}")


# ------------------------------------------------------------------ 2. audio
def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"command failed: {' '.join(cmd[:3])} ...\n{r.stderr[-1500:]}")
    return r.stdout


def mp3_to_wav(src, dst):
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
         "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", str(dst)])


def preset(emotion):
    """(rate %, pitch Hz, volume %) for an emotion, on top of the global speed and pitch."""
    r, p, v = EMOTION_OFFSETS.get(emotion, EMOTION_OFFSETS["neutral"])
    return (max(-50, min(60, VOICE_RATE + r)), max(-30, min(40, VOICE_PITCH + p)), max(-60, min(60, v)))


def smooth(params, prev):
    """Limit how far speed and pitch may jump from the previous beat, so emotion moves in steps."""
    if prev is None:
        return params
    r, p, v = params
    r = max(prev[0] - MAX_RATE_STEP, min(prev[0] + MAX_RATE_STEP, r))
    p = max(prev[1] - MAX_PITCH_STEP, min(prev[1] + MAX_PITCH_STEP, p))
    return (r, p, v)


async def tts_line(text, voice, params, out_mp3):
    import edge_tts
    rate, pitch, vol = params
    last = None
    for attempt in range(4):
        v = 0 if attempt >= 2 else vol          # the last two tries drop the loudness change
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
        except Exception as e:  # noqa: BLE001
            last = e
            log(f"  TTS retry {attempt + 1}: {str(e)[:150]}")
            await asyncio.sleep(2 ** attempt + random.random())
    raise RuntimeError(f"Edge TTS failed: {last}")


async def pick_voice(gender):
    pool = list(MALE_VOICES if gender == "male" else FEMALE_VOICES)
    try:
        import edge_tts
        available = {v["ShortName"] for v in await edge_tts.list_voices()}
        pool = [v for v in pool if v in available] or pool
    except Exception as e:  # noqa: BLE001
        log(f"  could not check voice list ({str(e)[:100]}), using defaults")
    return random.choice(pool)


def even_words(text, dur):
    ws = [w for w in text.split() if re.search(r"\w", w)]
    step = dur / max(len(ws), 1)
    return [(w, i * step, step * 0.9) for i, w in enumerate(ws)]


def plan_groups(lines):
    """Group lines into beats that are voiced together in ONE request, so the voice plans its
    pitch across the whole beat instead of restarting on every line. Returns lists of line indexes.
    A beat closes after a 'beat' or 'long' pause, after ~25 words at a natural break, or at 60 words.
    The shouted hook, and any other shout, always stand alone."""
    groups, cur, words = [], [], 0
    for i, ln in enumerate(lines):
        if ln["emotion"] == "shout":
            if cur:
                groups.append(cur)
            groups.append([i])
            cur, words = [], 0
            continue
        cur.append(i)
        words += len(ln["text"].split())
        if (ln["pause"] in ("beat", "long") or (ln["pause"] != "none" and words >= GROUP_SPLIT_WORDS)
                or words >= GROUP_MAX_WORDS):
            groups.append(cur)
            cur, words = [], 0
    if cur:
        groups.append(cur)
    return groups


def trim_silence(data, rate):
    """Cut the quiet lead-in and tail that every clip carries, and fade the edges (12 ms) so joins
    never click. Returns (pcm bytes, seconds removed from the start)."""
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


async def build_audio(script):
    """Voice the story beat by beat. Returns (words, total_seconds) and writes work/voiceover.wav."""
    WORK.mkdir(exist_ok=True)
    voice = await pick_voice(script["narrator_gender"])
    log(f"Narrator voice: {voice} (speed +{VOICE_RATE}%, pitch +{VOICE_PITCH}Hz)")
    lines = script["script"]
    groups = plan_groups(lines)
    log(f"Voicing {len(lines)} lines as {len(groups)} beats")
    all_words, frames, rate, cursor = [], [], 48000, 0.0
    planned_gap_after = set()          # word indexes followed by a deliberate pause (beat or long)
    prev = None
    for gi, idxs in enumerate(groups):
        glines = [lines[i] for i in idxs]
        text = " ".join(l["text"] for l in glines)
        emotion = Counter(l["emotion"] for l in glines).most_common(1)[0][0]
        params = preset(emotion)
        if emotion != "shout":
            params = smooth(params, prev)
        prev = None if emotion == "shout" else params
        log(f"Beat {gi + 1}/{len(groups)} ({emotion}, {len(text.split())} words, "
            f"speed {params[0]:+d}% pitch {params[1]:+d}Hz)")
        mp3, wav = WORK / f"beat_{gi}.mp3", WORK / f"beat_{gi}.wav"
        words = await tts_line(text, voice, params, mp3)
        mp3_to_wav(mp3, wav)
        with wave.open(str(wav), "rb") as w:
            rate = w.getframerate()
            raw = w.readframes(w.getnframes())
        data, lead = trim_silence(raw, rate)
        dur = len(data) / 2 / rate
        words = [(t.strip(), s, d) for t, s, d in words if re.search(r"\w", t)]
        if not words:
            log("  no word timings returned, spreading words evenly")
            words, lead = even_words(text, dur), 0.0
        expected = [len([w for w in l["text"].split() if re.search(r"\w", w)]) for l in glines]
        if sum(expected) == len(words):
            line_of = [i for i, c in zip(idxs, expected) for _ in range(c)]
        else:
            log("  word count differs from the script, captions for this beat use one line")
            line_of = [idxs[0]] * len(words)
        for (t, s, d), li in zip(words, line_of):
            start = cursor + min(max(0.0, s - lead), dur)
            end = cursor + min(max(0.0, s + d - lead), dur)
            all_words.append({"word": t, "start": start, "end": max(end, start + 0.05),
                              "line": li, "speaker": 0, "emph": is_emphasis(t)})
        frames.append(data)
        cursor += dur
        if gi < len(groups) - 1:
            tag = glines[-1]["pause"]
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
    gaps = [(all_words[i]["start"] - all_words[i - 1]["end"], i) for i in range(1, len(all_words))
            if (i - 1) not in planned_gap_after]
    worst = max(gaps)[0] if gaps else 0.0
    log(f"Pacing check: longest unplanned gap {worst:.2f}s, {len(planned_gap_after)} planned dramatic pause(s)")
    if worst > GAP_FAIL:
        raise RuntimeError(f"dead air of {worst:.2f}s between words (limit {GAP_FAIL}s)")
    if worst > GAP_WARN:
        log(f"  warning: a gap over {GAP_WARN}s was not marked as a dramatic pause")
    return all_words, cursor


# ------------------------------------------------------------------ 3. captions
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


# ------------------------------------------------------------------ 4. backgrounds (many clips) + render
def fetch_pexels(used_ids, dest):
    headers = {"Authorization": PEXELS_API_KEY}
    for attempt in range(8):
        q = random.choice(PEXELS_QUERIES)
        params = {"query": q, "per_page": 15, "page": random.randint(1, 4), "size": "medium"}
        if attempt < 5:
            params["orientation"] = "portrait"
        try:
            r = requests.get("https://api.pexels.com/videos/search", headers=headers, params=params, timeout=30)
            r.raise_for_status()
            vids = r.json().get("videos", [])
        except Exception as e:  # noqa: BLE001
            log(f"  Pexels search failed: {str(e)[:120]}")
            time.sleep(2)
            continue
        random.shuffle(vids)
        for v in vids:
            if v["id"] in used_ids or v.get("duration", 0) < 12:
                continue
            files = [f for f in v.get("video_files", [])
                     if f.get("file_type") == "video/mp4" and f.get("width") and f.get("height")
                     and 720 <= min(f["width"], f["height"]) <= 1440]
            if not files:
                continue
            f = min(files, key=lambda f: abs(min(f["width"], f["height"]) - 1080))
            log(f"Downloading background '{q}' (Pexels id {v['id']})")
            try:
                with requests.get(f["link"], stream=True, timeout=60) as resp:
                    resp.raise_for_status()
                    with open(dest, "wb") as out:
                        for chunk in resp.iter_content(1 << 20):
                            out.write(chunk)
            except Exception as e:  # noqa: BLE001
                log(f"  download failed: {str(e)[:120]}")
                continue
            if dest.stat().st_size > 200_000:
                return {"id": v["id"], "duration": float(v["duration"]), "path": dest, "source": "pexels"}
    raise RuntimeError("Could not download a background video from Pexels.")


VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}


def local_backgrounds():
    if not MEDIA_DIR.exists():
        return []
    return sorted(p for p in MEDIA_DIR.iterdir()
                  if p.suffix.lower() in VIDEO_EXTS and p.stat().st_size > 100_000)


def probe_duration(path):
    try:
        out = run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                   "-show_entries", "stream=codec_type:format=duration", "-of", "json", str(path)])
        info = json.loads(out)
        dur = float(info["format"]["duration"])
        return dur if info.get("streams") and dur > 3 else None
    except Exception:  # noqa: BLE001
        return None


def fetch_backgrounds(used_pexels_ids):
    """Return EVERY usable clip: all videos in the media folder (the 'media' release is downloaded there)."""
    sources = []
    for p in local_backgrounds():
        dur = probe_duration(p)
        if dur:
            sources.append({"id": p.name, "duration": dur, "path": p, "source": "local"})
        else:
            log(f"  skipping unreadable background file: {p.name}")
    if sources:
        log(f"Found {len(sources)} background video(s): " +
            ", ".join(f"{s['id']} ({s['duration']:.0f}s)" for s in sources))
        return sources
    if PEXELS_API_KEY:
        log("No usable files in the media folder, using Pexels stock footage")
        used = set(used_pexels_ids)
        for i in range(3):
            s = fetch_pexels(used, WORK / f"bg_{i}.mp4")
            used.add(s["id"])
            sources.append(s)
        return sources
    raise RuntimeError("No background video found. Put .mp4 files in the media folder "
                       "(or a release tagged media) or add a PEXELS_API_KEY secret.")


_scene_cache = {}


def scene_boundaries(src):
    """Times where the picture changes completely. In a compilation these are the joins between clips."""
    key = str(src["path"])
    if key in _scene_cache:
        return _scene_cache[key]
    times = []
    try:
        r = subprocess.run(
            ["ffmpeg", "-hide_banner", "-i", key, "-an", "-vf",
             f"fps=10,scale=320:-2,select='gt(scene,{SCENE_THRESHOLD})',showinfo", "-f", "null", "-"],
            capture_output=True, text=True, timeout=300)
        times = [float(t) for t in re.findall(r"pts_time:([0-9.]+)", r.stderr)]
    except Exception as e:  # noqa: BLE001
        log(f"  scene detection skipped for {src['id']}: {str(e)[:100]}")
    _scene_cache[key] = times
    return times


def snap_start(src, needed):
    """Start point inside a video that is longer than we need.
    Prefer a join between two clips, so we never start in the middle of a satisfying moment."""
    room = src["duration"] - needed - 0.2
    if room <= 0.5:
        return 0.0
    starts = [0.0] + [t for t in scene_boundaries(src) if t <= room]
    if len(starts) > 1:
        return random.choice(starts)
    return random.uniform(0, room)          # one continuous video with no joins: any point is fine


def plan_whole(sources, total, recent):
    """Plan which videos fill `total` seconds, WITHOUT cutting any clip in the middle.

    - A video shorter than the time left plays completely, first frame to last frame.
    - Only the very last video is shortened, at the point where the story ends.
    - Never the same video twice in a row (when there is more than one), and videos
      used least in recent days are picked first.
    """
    plan, covered, prev = [], 0.0, None
    usage = {s["id"]: recent.get(s["id"], 0) for s in sources}
    while covered < total - 0.35:          # the last frame is held for any leftover fraction of a second
        remaining = total - covered
        cands = [s for s in sources if s["id"] != prev] or sources
        least = min(usage[s["id"]] for s in cands)
        src = random.choice([s for s in cands if usage[s["id"]] == least])
        if src["duration"] <= remaining:
            start, length = 0.0, src["duration"]            # whole video
        else:
            start, length = snap_start(src, remaining), remaining
        usage[src["id"]] += 1
        plan.append((src, start, length))
        covered += length
        prev = src["id"]
    return plan


def make_boom(path):
    """A short low thump plus a noise burst, generated by ffmpeg, so no sound files are needed."""
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
         "-f", "lavfi", "-i", "sine=frequency=58:duration=0.7:sample_rate=48000",
         "-f", "lavfi", "-i", "anoisesrc=color=brown:duration=0.35:sample_rate=48000:amplitude=0.7",
         "-filter_complex",
         "[0:a]afade=t=out:st=0.04:d=0.66,volume=1.3[s];"
         "[1:a]highpass=f=180,afade=t=out:st=0:d=0.35[n];"
         "[s][n]amix=inputs=2:duration=longest:normalize=0,alimiter=limit=0.9,"
         "aformat=sample_rates=48000:channel_layouts=mono",
         str(path)])


def render(sources, duration, hook_end, recent):
    plan = plan_whole(sources, duration, recent)
    n = len(plan)
    log(f"Rendering video with FFmpeg: {n} whole clip(s): " + ", ".join(f"{s['id']} ({l:.0f}s)" for s, _, l in plan))
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
    chains = []
    for i, (src, start, length) in enumerate(plan):
        cmd += ["-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(src["path"])]
        chains.append(f"[{i}:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
                      f"setsar=1,fps=30,format=yuv420p,setpts=PTS-STARTPTS[v{i}]")
    cmd += ["-i", str(WORK / "voiceover.wav")]
    voice_idx = n
    use_sfx = HOOK_SFX
    if use_sfx:
        try:
            make_boom(WORK / "boom.wav")
            cmd += ["-i", str(WORK / "boom.wav")]
        except Exception as e:  # noqa: BLE001
            log(f"  impact sound skipped: {str(e)[:150]}")
            use_sfx = False
    joined = "".join(f"[v{i}]" for i in range(n))
    video = (f"{joined}concat=n={n}:v=1:a=0,tpad=stop_mode=clone:stop_duration=2,"
             f"subtitles=work/captions.ass:fontsdir={FONT_DIR}[vout]")
    voice = (f"[{voice_idx}:a]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,"
             f"volume={HOOK_BOOST}:enable='lt(t,{hook_end:.2f})'")
    if use_sfx:
        audio = (f"{voice}[vo];[{voice_idx + 1}:a]volume=0.8[bm];"
                 f"[vo][bm]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.93[aout]")
    else:
        audio = f"{voice},alimiter=limit=0.93[aout]"
    graph = ";".join(chains + [video, audio])
    out = WORK / "final.mp4"
    cmd += ["-filter_complex", graph, "-map", "[vout]", "-map", "[aout]",
            "-t", f"{duration:.2f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
            "-profile:v", "high", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)]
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


# ------------------------------------------------------------------ 5. metadata + upload
def build_metadata(script, sources=None):
    topical = [h for h in script["hashtags"] if h][:3]
    hashtags = []
    for h in topical + ["Shorts", "Scary", "Storytime"]:
        if h.lower() not in [x.lower() for x in hashtags]:
            hashtags.append(h)
    hashtags = hashtags[:5]
    summary = script["summary"] or script["title"]
    description = (
        f"{summary}\n\n"
        f"{' '.join('#' + h for h in hashtags)}\n\n"
        "A new scary story every day. Subscribe so you do not miss the next one.\n\n"
        "This is a fictional story written with AI and narrated with a synthetic voice. "
        "Any resemblance to real people or places is a coincidence."
    )
    if sources and any(s.get("source") == "pexels" for s in sources):
        description += "\nBackground footage: Pexels."
    tags, total = [], 0
    for t in script["keywords"] + topical + ["shorts", "horror story", "scary story", "creepy", "story time", "ai story"]:
        t = re.sub(r"[<>\"]", "", t).strip()[:30]
        if t and t.lower() not in [x.lower() for x in tags] and total + len(t) + 1 < 400:
            tags.append(t)
            total += len(t) + 1
    return {"title": script["title"], "description": description[:4800], "tags": tags}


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
    except Exception as e:  # noqa: BLE001
        raise RuntimeError(
            "YouTube login failed. The refresh token is probably expired or wrong. "
            "Check that your OAuth app is set to 'In production' and make a new token. "
            f"Details: {str(e)[:200]}")
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def upload(youtube, path, meta):
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
    base = {
        "snippet": {"title": meta["title"], "description": meta["description"], "tags": meta["tags"],
                    "categoryId": "24", "defaultLanguage": "en", "defaultAudioLanguage": "en"},
        "status": {"privacyStatus": PRIVACY, "selfDeclaredMadeForKids": False,
                   "containsSyntheticMedia": DISCLOSE_SYNTHETIC},
        "paidProductPlacementDetails": {"hasPaidProductPlacement": False},
    }
    attempts = [
        ("snippet,status,paidProductPlacementDetails", set()),
        ("snippet,status", {"paid"}),
        ("snippet,status", {"paid", "synthetic"}),
    ]
    last_error = None
    for parts, drop in attempts:
        body = json.loads(json.dumps(base))
        if "paid" in drop:
            body.pop("paidProductPlacementDetails", None)
        if "synthetic" in drop:
            body["status"].pop("containsSyntheticMedia", None)
        media = MediaFileUpload(str(path), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
        req = youtube.videos().insert(part=parts, body=body, media_body=media)
        try:
            log(f"Uploading as {PRIVACY} (parts: {parts}, dropped: {sorted(drop) or 'none'})")
            resp = None
            while resp is None:
                _, resp = req.next_chunk(num_retries=5)
            return resp["id"]
        except HttpError as e:
            last_error = e
            if e.resp.status == 400:
                log(f"  YouTube returned 400, trying a simpler request: {str(e)[:200]}")
                continue
            raise
    raise RuntimeError(f"Upload failed: {last_error}")


# ------------------------------------------------------------------ main
def check_settings():
    missing = []
    if not (GEMINI_API_KEY or GROQ_API_KEY):
        missing.append("GEMINI_API_KEY (or GROQ_API_KEY)")
    if not local_backgrounds() and not PEXELS_API_KEY:
        missing.append("a background: put .mp4 files in the media folder or add PEXELS_API_KEY")
    if not DRY_RUN:
        for name, val in (("YOUTUBE_CLIENT_ID", YT_CLIENT_ID), ("YOUTUBE_CLIENT_SECRET", YT_CLIENT_SECRET),
                          ("YOUTUBE_REFRESH_TOKEN", YT_REFRESH_TOKEN)):
            if not val:
                missing.append(name)
    if PRIVACY not in ("private", "unlisted", "public"):
        missing.append("PRIVACY must be private, unlisted or public")
    if missing:
        raise RuntimeError("Missing settings: " + "; ".join(missing))


def main():
    check_settings()
    WORK.mkdir(exist_ok=True)
    history = load_history()
    script = get_script(history)
    words, total = asyncio.run(build_audio(script))
    write_ass(words, WORK / "captions.ass")
    hook_end = max([w["end"] for w in words if w["line"] == 0] or [2.5]) + 0.25
    used_pexels = [i for h in history for i in h.get("pexels_ids", [])]
    sources = fetch_backgrounds(used_pexels)
    recent = Counter(n for h in history[-20:] for n in h.get("backgrounds", []))
    final, plan = render(sources, total, hook_end, recent)
    qa_check(final, total)
    meta = build_metadata(script, sources)
    (WORK / "metadata.json").write_text(json.dumps(meta, indent=1))
    log(f"Title: {meta['title']}")
    if DRY_RUN:
        log("DRY RUN: skipping upload. Download final.mp4 from the run's Artifacts.")
        return
    video_id = upload(get_youtube(), final, meta)
    log(f"Uploaded: https://youtube.com/shorts/{video_id}")
    dna = script.get("dna", {})
    history.append({"date": time.strftime("%Y-%m-%d"), "title": script["title"],
                    "genre": dna.get("genre"), "setting": dna.get("setting"),
                    "format": dna.get("format"), "twist": dna.get("twist"),
                    "backgrounds": sorted({s["id"] for s, _, _ in plan if s.get("source") == "local"}),
                    "pexels_ids": [s["id"] for s in sources if s.get("source") == "pexels"],
                    "youtube_id": video_id})
    save_history(history)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        print(f"\nERROR: {exc}", file=sys.stderr)
        sys.exit(1)
