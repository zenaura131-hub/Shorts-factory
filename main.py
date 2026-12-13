
"""Daily media task v5 (smooth narration + connected takes).

story -> editor polish -> grouped voice (one take per mood) -> word captions
      -> whole-clip background with hook knock -> upload.

Tunables (Settings > Secrets and variables > Actions > Variables):
  VOICE_RATE    speed boost %              (default 8)   e.g. 4 = gentle, 15 = fast
  VOICE_PITCH   pitch shift Hz             (default 2)   e.g. 0 = normal, 6 = brighter
  HOOK_SFX      true/false impact knock    (default true)
  PAUSE_SCALE   breath multiplier          (default 1.15) 0.8 tighter, 1.3 longer
  GROUP_MODE    "beat" (default) or "line" beat = one take per mood, cut for pauses;
                                           line = one take per line, for A/B comparison.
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
    "gemini-2.5-flash", "gemini-2.0-flash"]
GROQ_MODELS = [os.getenv("GROQ_MODEL")] if os.getenv("GROQ_MODEL") else [
    "llama-3.3-70b-versatile", "llama-3.1-8b-instant"]

PRIVACY = (os.getenv("PRIVACY") or "private").strip().lower()
DRY_RUN = (os.getenv("DRY_RUN") or "false").strip().lower() == "true"
DISCLOSE_SYNTHETIC = env_bool("DISCLOSE_SYNTHETIC", True)

VOICE_RATE = env_int("VOICE_RATE", 8)
VOICE_PITCH = env_int("VOICE_PITCH", 2)
SCENE_THRESHOLD = env_float("SCENE_THRESHOLD", 0.4)
HOOK_SFX = env_bool("HOOK_SFX", True)
HOOK_BOOST = 1.4
PAUSE_SCALE = env_float("PAUSE_SCALE", 1.15)
GROUP_MODE = (os.getenv("GROUP_MODE") or "beat").strip().lower()
if GROUP_MODE not in ("beat", "line"):
    GROUP_MODE = "beat"

WORK = Path("work")
STATE = Path("state/history.json")
MEDIA_DIR = Path("media")
ALT_MEDIA_DIR = Path("backgrounds")
FONT_DIR = "fonts"
TAIL = 0.40
MIN_WORDS, MAX_WORDS = 90, 210
MIN_SECONDS, MAX_SECONDS = 15.0, 175.0

PAUSES = {k: v * PAUSE_SCALE for k, v in {"none": 0.10, "short": 0.32, "beat": 0.70, "long": 1.20}.items()}
GROUP_MAX_WORDS = 60
MAX_RATE_STEP = 10
MAX_PITCH_STEP = 4
SILENCE_LEVEL = 250
GAP_WARN, GAP_FAIL = 0.6, 1.2


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


# ------------------------------------------------------------------ story DNA
GENRES = [
    "a first love that ended suddenly",
    "watching them move on while you're still healing",
    "a friendship that quietly became more",
    "the one who got away",
    "a breakup with no closure",
    "loving someone you never told",
    "an almost-love story",
    "the last conversation before they left",
    "seeing them happy with someone new",
    "a promise that was never kept",
    "growing apart from your person",
    "the friend who was always there",
    "a random Tuesday that changed everything",
    "an ordinary night that turned strange",
    "a small moment you can't forget",
    "a conversation with a stranger that stuck with you",
    "the last day of high school",
    "a school hallway you'll never forget",
    "the teacher who believed in you",
    "the group of friends that felt like home",
    "a friend who moved away",
    "a family dinner that changed the way you see them",
    "a moment at work that made you question everything",
    "a late-night walk home",
    "the summer before everything changed",
    "a bus ride that felt like a movie",
    "a rainstorm that ruined the plan but saved the day",
    "a song that takes you back to one specific moment",
    "a text message you read a hundred times",
    "the year you learned what you actually wanted",
    "the day you decided to stop pretending",
    "a stranger who was kind at the exact right moment",
    "a moment of loneliness that felt permanent",
    "learning to be okay alone",
    "a moment of finally letting go",
    "the realization that you've changed",
    "a place that no longer feels like home",
    "a friendship that faded for no reason",
    "a person you miss but wouldn't call",
    "a chapter you had to close",
]
SETTINGS = [
    "a rainy city sidewalk",
    "an empty apartment after they moved out",
    "the coffee shop where you first met",
    "a shared bedroom that no longer smells like them",
    "a phone screen at 3am, typing and deleting a message",
    "a wedding you weren't invited to",
    "a train ride home from saying goodbye",
    "a bedroom with a photo still on the wall",
    "a city you moved to for them",
    "a party where you see them again",
    "an old photo album on a shelf",
    "a playlist you can't delete",
    "their favorite restaurant, alone",
    "an old jacket still hanging in your closet",
    "a call that goes straight to voicemail",
    "the parking lot outside their new place",
    "a shared apartment the day before the lease ends",
    "the last bus home on a Tuesday",
    "the passenger side of their car",
    "a rooftop at sunset",
    "a school hallway at 3:07 p.m.",
    "the back seat of your friend's car",
    "a family dining table on a Sunday",
    "a job site at the end of a long shift",
    "a gas station at 11:58 p.m.",
    "a hospital waiting room",
    "a family dinner where you're both pretending",
]
HOOK_STYLES = [
    "A confession: \"I loved someone for <specific time> and they never knew.\"",
    "A quiet, devastating observation: \"<Something normal> — and that's when I knew.\"",
    "A phrase you said: \"I said '<exact words>' and meant it. They didn't.\"",
    "A count: \"<Number> days since <specific thing>. I stopped counting.\"",
    "A contradiction: \"Everyone said we were perfect. We weren't.\"",
    "A specific sensory memory from one moment: \"<A tiny detail from a single memory>.\"",
    "A realization: \"The worst part wasn't <expected thing>. It was <the real thing>.\"",
    "A painful question the viewer relates to: \"<A question the reader has asked themselves>?\"",
    "A direct address: \"If you're still waiting for their text back, this is for you.\"",
    "A small, specific confession: \"I still have their <specific object>.\"",
]
TWISTS = [
    "the narrator was the one who ended it, and only now realizes they regret it",
    "the person they loved reached out on the exact day the narrator stopped waiting",
    "the narrator was wrong about who ended things",
    "the person they loved was going through the same pain, silently",
    "the friend who 'warned' the narrator was secretly in love with them",
    "the narrator pushed them away, and only now sees it",
    "the person they're grieving is still alive and just moved on",
    "the breakup was the best thing that ever happened to the narrator",
    "the narrator is hearing their ex say the exact words they once said to someone else",
    "the relationship wasn't as perfect as the narrator remembers it",
    "the narrator never actually told them how they felt",
    "the message they wrote was never sent",
    "the narrator and their ex are both healing, at the same speed, in different cities",
    "the ordinary Tuesday was the last ordinary one they'd ever have together",
    "the friend who seemed fine was the one who needed the narrator most",
    "the narrator's memory of that day is the version they invented to survive it",
    "the stranger remembered the narrator for years after that one small kindness",
]
ENDINGS = [
    "a last line that quietly accepts what happened",
    "a last line that turns the pain into something almost peaceful",
    "a last line that echoes the hook and closes the loop",
    "a last line addressed to the person they loved, or to the viewer",
    "a last line that reveals they still aren't over it",
    "a last line that shows a small, real sign of moving on",
]
FORMATS = [
    "a confession spoken directly to the viewer",
    "a letter written to the person you loved",
    "a story told in past tense, calm and precise",
    "a story told in present tense as it's relived",
    "a series of moments strung together like a memory",
    "a direct address to the person who broke you",
    "a quiet, level account of the end",
    "a story told backwards, from the end to the beginning",
]
EMOTIONS = ["neutral", "sad", "tender", "reflective", "broken", "nervous",
            "whisper", "shout", "happy", "angry", "shocked"]
OK_LABELS = {"rule", "note", "warning", "sign", "update", "reminder", "remember", "important",
             "caution", "tip", "fact", "day", "night", "step", "number", "last", "first", "second", "third"}

EMOTION_OFFSETS = {
    "neutral":    (0,   0,   0),
    "angry":      (4,   -2,  12),
    "nervous":    (6,   3,   0),
    "sad":        (-10, -4,  -5),
    "shocked":    (3,   6,   10),
    "happy":      (4,   3,   4),
    "whisper":    (-6,  -1,  -25),
    "shout":      (4,   8,   25),
    "tender":     (-4,  -2,  -8),
    "broken":     (-12, -6,  -10),
    "reflective": (-6,  -2,  -3),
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
    r"(little did i know|butterflies? in my stomach|in that moment|couldn't help but|"
    r"felt like forever|the one that got away|my heart shattered|a piece of me died|"
    r"shivers? (ran )?down|chill (ran|went) down|blood ran cold|heart pounded|"
    r"heart skipped|dark and stormy|never believed in ghosts|to this day|pitch[- ]black|"
    r"sent a chill|my blood froze|a sense of dread)", re.I)
BAD_OPENERS = re.compile(r"^(hey|hi|hello|welcome|so|okay|ok|alright|have you ever|let me tell you|this is a story)\b", re.I)

PEXELS_QUERIES = ["rain on window", "city at night", "ocean waves", "sunset clouds",
                  "coffee steam", "walking away", "street lights", "rain on car",
                  "foggy morning", "clouds moving", "candle flame", "night sky",
                  "train window", "autumn leaves", "snow falling"]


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
    prompt = f"""You are an elite first-person storyteller who writes for YouTube Shorts. ONE narrator reads your story aloud, calm and precise, over a soft background video. It must hook in the first second and never let go. Write ONE original first-person story.

THIS STORY'S DNA
- Genre: {dna['genre']}
- Setting: {dna['setting']}
- Story format: {dna['format']}
- Hook pattern: {dna['hook']}
- Emotional twist: {dna['twist']}
- Ending: {dna['ending']}
- Do NOT reuse the topic, names or ideas of these recent titles: {avoid}

THE STORY
One narrator, first person (I, me, my). A real, specific, small moment that feels like memory. Could be love, a random Tuesday, a school hallway, a group of friends, a family dinner, a job that broke you, a stranger who was kind at the right moment, the year you learned what you actually wanted. The best ones feel like the viewer's own memory. Specific objects, times, small details — "a Tuesday in October" beats "one day", "the passenger seat of his Corolla" beats "his car".

THE NARRATOR
One person, first person. The narrator may address "you" (the person the story is about, or the viewer). No other speakers, no back-and-forth dialogue, no "Name:" before lines. A short quoted phrase inside a line is fine.

THE HOOK (line 1) — most important line
- Spoken right at the start, before the viewer can scroll.
- 6 to 14 words. ONE complete, specific, devastating statement. Concrete nouns.
- It must make the viewer feel seen: "that's me" or "I know exactly who this is about."
- Quiet and precise can hit harder than loud. "I loved someone for six years and they never knew." beats "SHE LEFT ME!!"
- Never start with a greeting, "so", "okay", "let me tell you", "this is a story", or "have you ever". Never end line 1 with "...".

STRUCTURE (125 to 155 words total, 8 to 12 lines)
1. HOOK (line 1) — the devastating statement.
2. GROUNDING (lines 2-3) — who, when, where, one vivid specific memory-detail. Move fast.
3. THE BUILD (lines 4-8) — small specific moments that escalate. The hopeful early days, the first hairline crack, the exact moment you knew. Show, don't tell. Never repeat a beat.
4. THE TURN (lines 9-10) — the realization, the end, or the truth you couldn't see then.
5. TWIST + LAST LINE (final 1-2 lines) — deliver the twist, then land the ending. When possible, echo the hook so the Short loops on replay.

WRITING CRAFT
- Written to be HEARD. Natural spoken English with contractions. Short sentences, commas for small breaths, no tongue-twisters.
- Be specific. Exact dates, times, objects, names of songs, colors, weather, what was on the radio.
- Show, do not tell. Never write "I was sad" or "I was heartbroken". Show what the narrator sees, hears, and does.
- Imply, do not explain. Keep the deepest feeling half-stated. Never explain the twist.
- Keep one consistent tense. Do not start more than two lines in a row with the same word.
- Banned cliches: "little did I know", "butterflies in my stomach", "in that moment", "I couldn't help but", "it felt like forever", "the one that got away", "my heart shattered", "a piece of me died".

LINES, PAUSES AND ENDINGS (this controls how the narrator sounds, so follow it exactly)
- Write by THOUGHT, not by sentence. One line is one complete beat of meaning, 6 to 22 words. A line may contain several short sentences — the narrator pauses naturally inside a line. Do NOT split a smooth sentence into two lines just to add pauses.
- Every line has a "pause": the silence AFTER it, before the next line.
  * "none"   = the thought is still being built. The next line completes it. Use ONLY for mid-sentence continuations and cliffhangers: "I opened the door —" / "nothing." No silence is inserted. If in doubt, do NOT use "none".
  * "short"  = the default. A brief breath between two related thoughts (~0.3s).
  * "beat"   = a dramatic pause that lets the listener feel what was just said (~0.7s). At most 4 in the whole story. Use it for the second half of a two-part reveal.
  * "long"   = a heavy silence (~1.2s). At most 1 in the whole story. Only right before the single most important line.
- TWO-PART REVEALS: If line B lands as the punchline of line A (e.g. "I said I was fine." / "I wasn't." OR "She said she'd call." / "She never did."), line A MUST have pause "short" or "beat". Never "none". Never merge them into one long line — split them so the two halves hit separately.
- Vary pause types. A story where every line is "short" feels monotone. Aim for mostly "short" with 2-3 well-placed "beat" and 0-1 "long".
- Line endings: a line with pause "none" ends with a comma, a dash or "..." (it continues into the next line). A line that closes a beat ends with a period. No more than a third of the lines end in a period. Use "?" for a real question.
- Expressive marks, used rarely: "!" at most once per three lines; ALL-CAPS for at most 2 words total, only on the one word that carries the emotional meaning; a dash for a sharp interruption. Never write stage directions such as [whisper] or (softly).

SAFETY
Original story only: no real people, real brands or real news events. Safe for general audiences: no sexual content, no minors in romantic or intimate situations, no graphic self-harm or suicide depiction, no drugs, no hate. The feeling comes from honesty and specificity, not shock.

DELIVERY AND METADATA
- narrator_gender must be exactly "male" or "female".
- Each line has an emotion, one of: {', '.join(EMOTIONS)}. Match the emotion to what the line is doing. Use "sad", "tender", "broken" or "reflective" for the hook if it is quiet and precise. Use "shout" only if the line is a genuine cry of emotion, and at most once after line 1.
- title: honest and intriguing, max 70 characters, no emoji, no hashtags, no ALL CAPS.
- summary: 2 natural sentences, max 250 characters, mention the situation but do not reveal the twist.
- hashtags: exactly 3 topical single words (no # symbol).
- keywords: 5 to 8 short search phrases people might type to find this story.

Output ONLY a JSON object, no markdown, in this exact shape:
{{"title": "...", "summary": "...", "hashtags": ["a","b","c"], "keywords": ["..."], "narrator_gender": "male",
 "script": [{{"text": "...", "emotion": "sad", "pause": "short"}}]}}"""
    return prompt, dna


def build_editor_prompt(draft):
    return f"""You are a ruthless script editor for viral first-person YouTube Shorts. Improve the DRAFT below and return the improved version.

EDIT GOALS, in this order
1. Make the hook (line 1) sharper, quieter and more specific. 6 to 14 words. It must make a stranger feel seen. It must not be a greeting or start with "so", "okay" or "have you ever".
2. Cut filler. Delete any line that does not add a NEW specific detail or move the story forward.
3. Replace generic words (sad, happy, weird, strange, thing) with concrete details (times, objects, sounds, smells, exact phrases).
4. Show, do not tell. Replace any statement of emotion with what the narrator sees, hears or does.
5. Every line is ONE complete thought of 6 to 22 words. Merge two short lines that are really one thought. Keep each line's "pause" (none, short, beat, long: at most 3 beats and 1 long). A line ending with a comma or a dash takes no pause (fixes the "Don't turn the corner ... because" gap).
6. Make the last line land hard. Where possible it echoes the hook so the Short loops.
7. Keep the core idea and twist. Keep one narrator, the same safety rules, 125 to 155 words, 8 to 12 lines.
8. Do not use these cliches: "little did I know", "butterflies in my stomach", "in that moment", "I couldn't help but", "the one that got away", "my heart shattered", "it felt like forever".

Pick the hook's emotion for what it actually is — "sad", "broken", "reflective", "whisper", "tender" or "shout" all work. Use "shout" only if it genuinely is one. Other emotions must be one of: {', '.join(EMOTIONS)}.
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
    t = re.sub(r"\[[^\]]{0,40}\]", " ", str(t))
    t = re.sub(r"[\U00010000-\U0010ffff]", "", t)
    t = re.sub(r"[*_#`~<>{}\\|\[\]]", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return re.sub(r"\s+([.,!?;:])", r"\1", t)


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
    if lines[-1]["pause"] == "long":
        lines[-1]["pause"] = "beat"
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
    r, p, v = EMOTION_OFFSETS.get(emotion, EMOTION_OFFSETS["neutral"])
    return (max(-50, min(60, VOICE_RATE + r)), max(-30, min(40, VOICE_PITCH + p)), max(-60, min(60, v)))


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


def plan_groups(lines, mode):
    """Group lines into beats voiced in one TTS request.
    mode="beat": consecutive lines of the same emotion join one take. Pauses between lines in a
      take are inserted by cutting at the quietest point. Beats split on emotion change, on
      "beat"/"long" pauses, and on word-count limits. Shouts always stand alone.
    mode="line": every line is its own take, for A/B comparison."""
    if mode == "line":
        return [[i] for i in range(len(lines))]
    groups, cur, cur_emo, words = [], [], None, 0
    for i, ln in enumerate(lines):
        emo = ln["emotion"]
        if emo == "shout":
            if cur:
                groups.append(cur)
            groups.append([i])
            cur, cur_emo, words = [], None, 0
            continue
        if cur_emo is not None and emo != cur_emo:
            groups.append(cur)
            cur, words = [], 0
        cur.append(i)
        cur_emo = emo
        words += len(ln["text"].split())
        if ln["pause"] in ("beat", "long") or words >= GROUP_MAX_WORDS:
            groups.append(cur)
            cur, cur_emo, words = [], None, 0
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


def find_quietest_time(pcm, rate, t_lo, t_hi):
    """Return the center time of the quietest 20ms window in [t_lo, t_hi]."""
    win = int(0.02 * rate)
    i_lo = max(0, int(t_lo * rate))
    i_hi = min(len(pcm), int(t_hi * rate))
    if i_hi - i_lo <= win:
        return (t_lo + t_hi) / 2
    best_i, best_e = i_lo, None
    step = max(1, win // 4)
    for i in range(i_lo, i_hi - win + 1, step):
        e = sum(map(abs, pcm[i:i + win]))
        if best_e is None or e < best_e:
            best_e = e
            best_i = i
    return (best_i + win // 2) / rate


def end_gap_for(text, pause_tag):
    """A line ending with a comma or dash continues into the next line, so no pause is inserted."""
    text = text.rstrip()
    if text.endswith(",") or text.endswith("\u2014") or text.endswith("-"):
        return PAUSES["none"]
    return PAUSES[pause_tag]


async def build_audio(script):
    """Voice the story in takes, insert planned pauses, and return (words, total_seconds)."""
    WORK.mkdir(exist_ok=True)
    voice = await pick_voice(script["narrator_gender"])
    log(f"Narrator: {voice} (speed +{VOICE_RATE}%, pitch +{VOICE_PITCH}Hz, mode={GROUP_MODE})")
    lines = script["script"]
    groups = plan_groups(lines, GROUP_MODE)
    log(f"Voicing {len(lines)} lines as {len(groups)} take(s)")
    all_words, frames, gap_log = [], [], []
    rate, cursor, prev_params = 48000, 0.0, None
    from array import array

    for gi, idxs in enumerate(groups):
        glines = [lines[i] for i in idxs]
        original_tokens = []
        for l in glines:
            original_tokens.extend(l["text"].split())
        emphasis_positions = {j for j, t in enumerate(original_tokens) if is_emphasis(t)}
        tts_text = " ".join(t.lower() if is_emphasis(t) else t for t in original_tokens)

        emotion = Counter(l["emotion"] for l in glines).most_common(1)[0][0]
        params = preset(emotion)
        if emotion != "shout":
            params = smooth(params, prev_params)
        prev_params = None if emotion == "shout" else params

        log(f"Take {gi + 1}/{len(groups)} ({emotion}, {len(original_tokens)} words, "
            f"speed {params[0]:+d}% pitch {params[1]:+d}Hz)")

        mp3 = WORK / f"take_{gi}.mp3"
        wav = WORK / f"take_{gi}.wav"
        words = await tts_line(tts_text, voice, params, mp3)
        mp3_to_wav(mp3, wav)
        with wave.open(str(wav), "rb") as w:
            rate = w.getframerate()
            raw = w.readframes(w.getnframes())
        data, lead = trim_silence(raw, rate)
        beat_dur = len(data) / 2 / rate

        pcm = array("h")
        pcm.frombytes(data)
        if sys.byteorder == "big":
            pcm.byteswap()

        words = [(t.strip(), s, d) for t, s, d in words if re.search(r"\w", t)]
        if not words:
            log("  no word timings from TTS, spreading evenly")
            words = even_words(tts_text, beat_dur)
            lead = 0.0
        adj = [(t, max(0.0, s - lead), max(0.05, d)) for t, s, d in words]

        expected = [len([w for w in l["text"].split() if re.search(r"\w", w)]) for l in glines]
        if sum(expected) == len(adj):
            line_of = [li for li, c in zip(idxs, expected) for _ in range(c)]
        else:
            log("  word count mismatch, captions use first line of this take")
            line_of = [idxs[0]] * len(adj)

        cut_points = []
        for li_local in range(len(glines) - 1):
            line_idx = idxs[li_local]
            gap = end_gap_for(lines[line_idx]["text"], lines[line_idx]["pause"])
            last_j = max(j for j, lo in enumerate(line_of) if lo == line_idx)
            next_j = min(j for j, lo in enumerate(line_of) if lo == idxs[li_local + 1])
            end_t = adj[last_j][1] + adj[last_j][2]
            start_t = adj[next_j][1]
            cut_t = (end_t + start_t) / 2 if start_t - end_t < 0.02 else find_quietest_time(pcm, rate, end_t, start_t)
            cut_points.append((cut_t, gap))

        last_line = glines[-1]
        trailing_gap = end_gap_for(last_line["text"], last_line["pause"])
        if gi == len(groups) - 1:
            trailing_gap = 0.0

        boundaries = [0.0] + [c[0] for c in cut_points] + [beat_dur]
        for k in range(len(boundaries) - 1):
            seg_lo, seg_hi = boundaries[k], boundaries[k + 1]
            gap = cut_points[k][1] if k < len(cut_points) else trailing_gap
            i_lo = max(0, min(len(pcm), int(seg_lo * rate)))
            i_hi = max(i_lo, min(len(pcm), int(seg_hi * rate)))
            seg_arr = pcm[i_lo:i_hi]
            if sys.byteorder == "big":
                seg_arr = array("h", seg_arr)
                seg_arr.byteswap()
            seg_origin = cursor
            for j, ((t, s, d), li) in enumerate(zip(adj, line_of)):
                if seg_lo <= s < seg_hi:
                    emph = (len(adj) == len(original_tokens)) and (j in emphasis_positions)
                    final_start = seg_origin + (s - seg_lo)
                    all_words.append({"word": t, "start": final_start,
                                      "end": final_start + d,
                                      "line": li, "speaker": 0, "emph": emph})
            frames.append(seg_arr.tobytes())
            cursor += (seg_hi - seg_lo)
            if gap > 0:
                frames.append(b"\x00" * int(gap * rate) * 2)
                if gap >= GAP_WARN and all_words:
                    gap_log.append(len(all_words) - 1)
                cursor += gap

    frames.append(b"\x00" * (int(TAIL * rate)) * 2)
    cursor += TAIL
    with wave.open(str(WORK / "voiceover.wav"), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(b"".join(frames))

    planned = set(gap_log)
    gaps = [(all_words[i]["start"] - all_words[i - 1]["end"], i) for i in range(1, len(all_words))
            if (i - 1) not in planned]
    worst = max(g[0] for g in gaps) if gaps else 0.0
    log(f"Pacing: longest unplanned gap {worst:.2f}s, {len(gap_log)} planned pause(s)")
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
    out = [ASS_HEADER]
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
            out.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Default,,0,0,0,,{pop}{' '.join(parts)}\n")
    Path(path).write_text("".join(out), encoding="utf-8")


# ------------------------------------------------------------------ 4. backgrounds + render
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
    """Check both `media/` and `backgrounds/` (whichever was extracted from the release)."""
    results = []
    for folder in (MEDIA_DIR, ALT_MEDIA_DIR):
        if not folder.exists() or not folder.is_dir():
            continue
        results.extend(p for p in folder.iterdir()
                       if p.suffix.lower() in VIDEO_EXTS and p.stat().st_size > 100_000)
    return sorted(results)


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
        log("No usable files in media/ or backgrounds/, using Pexels stock footage")
        used = set(used_pexels_ids)
        for i in range(3):
            s = fetch_pexels(used, WORK / f"bg_{i}.mp4")
            used.add(s["id"])
            sources.append(s)
        return sources
    raise RuntimeError("No background video found. Put .mp4 files in `media/` (or `backgrounds/`) "
                       "(or a release tagged `media`) or add a PEXELS_API_KEY secret.")


_scene_cache = {}


def scene_boundaries(src):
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
    room = src["duration"] - needed - 0.2
    if room <= 0.5:
        return 0.0
    starts = [0.0] + [t for t in scene_boundaries(src) if t <= room]
    if len(starts) > 1:
        return random.choice(starts)
    return random.uniform(0, room)


def plan_whole(sources, total, recent):
    plan, covered, prev = [], 0.0, None
    usage = {s["id"]: recent.get(s["id"], 0) for s in sources}
    while covered < total - 0.35:
        remaining = total - covered
        cands = [s for s in sources if s["id"] != prev] or sources
        least = min(usage[s["id"]] for s in cands)
        src = random.choice([s for s in cands if usage[s["id"]] == least])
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
    """A short, sharp knock — audible on small phone speakers (sine+noise transient, ~320 Hz)."""
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
         "-f", "lavfi", "-i", "sine=frequency=320:duration=0.18:sample_rate=48000",
         "-f", "lavfi", "-i", "anoisesrc=color=white:duration=0.06:sample_rate=48000:amplitude=0.5",
         "-filter_complex",
         "[0:a]volume=0.9,afade=t=in:st=0:d=0.002,afade=t=out:st=0.02:d=0.16[s];"
         "[1:a]highpass=f=600,lowpass=f=3500,afade=t=out:st=0:d=0.06,volume=0.8[n];"
         "[s][n]amix=inputs=2:duration=longest:normalize=0,alimiter=limit=0.9,"
         "aformat=sample_rates=48000:channel_layouts=mono",
         str(path)])


def render(sources, duration, hook_end, recent):
    plan = plan_whole(sources, duration, recent)
    n = len(plan)
    log(f"Rendering with FFmpeg: {n} whole clip(s): " + ", ".join(f"{s['id']} ({l:.0f}s)" for s, _, l in plan))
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
    for h in topical + ["Shorts", "Storytime", "Relatable"]:
        if h.lower() not in [x.lower() for x in hashtags]:
            hashtags.append(h)
    hashtags = hashtags[:5]
    summary = script["summary"] or script["title"]
    description = (
        f"{summary}\n\n"
        f"{' '.join('#' + h for h in hashtags)}\n\n"
        "A new story every day. Subscribe so you do not miss the next one.\n\n"
        "This is a fictional story written with AI and narrated with a synthetic voice. "
        "Any resemblance to real people or places is a coincidence."
    )
    if sources and any(s.get("source") == "pexels" for s in sources):
        description += "\nBackground footage: Pexels."
    tags, total = [], 0
    for t in script["keywords"] + topical + ["shorts", "story time", "sad story", "relatable",
                                             "life story", "emotional story", "ai story"]:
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
                    "categoryId": "22", "defaultLanguage": "en", "defaultAudioLanguage": "en"},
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
        missing.append("a background: put .mp4 files in `media/` (or `backgrounds/`) or add PEXELS_API_KEY")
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
