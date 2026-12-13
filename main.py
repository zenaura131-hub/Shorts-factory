"""Daily media task v5 (connected narration, life + emotional stories).

story -> editor polish -> fast, pitched voice (loud hook) -> word captions
      -> background made of WHOLE clips (never cut mid-moment) with hook impact sound -> upload.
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
YT_CLIENT_ID = os.getenv("YOUTUBE_CLIENT_ID", "")
YT_CLIENT_SECRET = os.getenv("YOUTUBE_CLIENT_SECRET", "")
YT_REFRESH_TOKEN = os.getenv("YOUTUBE_REFRESH_TOKEN", "")

GEMINI_MODELS = [os.getenv("GEMINI_MODEL")] if os.getenv("GEMINI_MODEL") else [
    "gemini-flash-latest", "gemini-3-flash-preview"]
GROQ_MODELS = [os.getenv("GROQ_MODEL")] if os.getenv("GROQ_MODEL") else [
    "openai/gpt-oss-120b", "qwen/qwen3.6-27b"]

PRIVACY = (os.getenv("PRIVACY") or "private").strip().lower()
DRY_RUN = (os.getenv("DRY_RUN") or "false").strip().lower() == "true"
DISCLOSE_SYNTHETIC = env_bool("DISCLOSE_SYNTHETIC", True)

VOICE_RATE = env_int("VOICE_RATE", 10)
VOICE_PITCH = env_int("VOICE_PITCH", 2)
SCENE_THRESHOLD = env_float("SCENE_THRESHOLD", 0.4)
HOOK_SFX = env_bool("HOOK_SFX", True)
HOOK_BOOST = env_float("HOOK_BOOST", 1.25)
GROUP_MODE = (os.getenv("GROUP_MODE") or "cut").strip().lower()

WORK = Path("work")
STATE = Path("state/history.json")
MEDIA_DIRS = [Path("media"), Path("backgrounds")]   # either folder works
FONT_DIR = "fonts"
TAIL = 0.40
MIN_WORDS, MAX_WORDS = 90, 210
MIN_SECONDS, MAX_SECONDS = 15.0, 175.0

PAUSE_SCALE = env_float("PAUSE_SCALE", 1.0)
PAUSES = {k: v * PAUSE_SCALE for k, v in {"none": 0.10, "short": 0.32, "beat": 0.70, "long": 1.20}.items()}
GROUP_MAX_WORDS = 45
GROUP_RATE_GAP = 8
GROUP_PITCH_GAP = 4
MAX_RATE_STEP = 10
MAX_PITCH_STEP = 4
SILENCE_LEVEL = 250
GAP_WARN, GAP_FAIL = 0.6, 1.2


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


# ------------------------------------------------------------------ story DNA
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
    "A quiet observation: \"<Something normal> — and that's when I knew.\"",
    "A phrase you said: \"I said '<exact words>' and meant it. They didn't.\"",
    "A count: \"<Number> <days/weeks/years> since <specific thing>. I stopped counting.\"",
    "A contradiction: \"Everyone said <comforting claim>. They were wrong.\"",
    "A specific sensory detail from one small memory: \"<A tiny, ordinary thing from that day>.\"",
    "A realization: \"The worst part wasn't <expected thing>. It was <the real thing>.\"",
    "A painful question: \"<A question the viewer has asked themselves>?\"",
    "A direct address to the viewer: \"If you're still <specific relatable thing>, this is for you.\"",
    "A small confession: \"I still have <specific ordinary object>.\"",
    "A memory that starts ordinary: \"It was a <specific weekday>. Nothing was supposed to happen.\"",
    "A small moment that meant everything to you: \"<Small moment>. They don't even remember it.\"",
    "A goodbye you didn't know was one: \"I didn't know it was the last time.\"",
    "A friend memory: \"I had a friend who <specific thing>. We don't talk anymore.\"",
    "A specific time and moment: \"<Exact time>. <Small, specific moment>.\"",
    "An ordinary detail that broke you: \"<Small ordinary thing> — and I haven't been the same since.\"",
    "A question you asked yourself: \"When did we stop <specific thing we used to do>?\"",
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
    "the narrator was the one everyone was worried about",
]
ENDINGS = [
    "a last line that quietly accepts what happened",
    "a last line that turns the pain into something almost peaceful",
    "a last line that echoes the hook and closes the loop",
    "a last line addressed to the person they loved, or to the viewer",
    "a last line that reveals they still aren't over it",
    "a last line that shows a small, real sign of moving on",
    "a last line that admits the truth they'd been avoiding",
    "a last line that reframes the whole story with one word",
]
FORMATS = [
    "a confession spoken directly to the viewer", "a story told in past tense, calm and precise",
    "a story told in present tense as it's relived", "a series of moments strung together like a memory",
    "a direct address to the person who broke you", "a quiet, level account of the end",
    "a story told backwards, from the end to the beginning", "a diary entry",
    "a voice memo the narrator is replaying",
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
BAD_OPENERS = re.compile(r"^(hey|hi|hello|welcome|so|okay|ok|alright|have you ever|let me tell you|this is a story)\b", re.I)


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
    prompt = f"""You are an elite first-person storyteller who writes for YouTube Shorts. ONE narrator reads your story aloud, calm and precise, over a soft background video. It must hook in the first second and never let go. Write ONE original, fictional, first-person story about a real human moment.

WHAT THE STORY IS
A small, specific, true-feeling moment from a real life. The kind of thing a real person would post at 2am. It can be about:
- Love: falling, breaking, healing, watching someone move on, almost-love, losing someone.
- Friendship: drifting apart, one perfect moment, the friend you lost, the friend who stayed.
- School: the last day, a hallway moment, the teacher who saw you, the group that didn't survive.
- Family: a small fight, a quiet realisation, the moment you saw your parents as people.
- Everyday life: a random Tuesday, a night that felt like nothing, a small decision that changed everything.
- Ordinary moments that turned out not to be ordinary.

REQUIRED: choose the tone that fits {dna['genre']} — do NOT force it into a romance if the genre is about friendship, school, family, or an ordinary day.

THIS STORY'S DNA
- Genre: {dna['genre']}
- Setting: {dna['setting']}
- Format: {dna['format']}
- Hook pattern: {dna['hook']}
- Emotional twist: {dna['twist']}
- Ending: {dna['ending']}
- Do NOT reuse the topic, names or ideas of these recent titles: {avoid}

THE NARRATOR
One person, first person (I, me, my). The narrator may address "you" (a specific person, or the viewer). No other speakers, no back-and-forth dialogue, no "Name:" before lines. A short quoted phrase inside a line is fine.

THE HOOK (line 1) — the most important line
- Spoken right at the start, before the viewer can scroll.
- 6 to 14 words. ONE complete, specific, devastating, or quietly resonant statement.
- It must make the viewer feel seen: "that's me" or "I know exactly who this is about."
- Quiet and precise can hit harder than loud. "I loved someone for six years and they never knew." beats "SHE LEFT ME!!" — and "It was a Tuesday. Nothing was supposed to happen." hits just as hard.
- Never start with a greeting, "so", "okay", "let me tell you", "this is a story", or "have you ever". Never end line 1 with "...".

STRUCTURE (125 to 155 words in total, 8 to 12 lines)
1. HOOK (line 1) — the devastating statement.
2. GROUNDING (lines 2-3) — who, when, where, plus one vivid specific memory-detail. Move fast.
3. THE BUILD (lines 4-8) — small, specific moments that escalate. The hopeful early part, the first hairline crack, the exact moment you knew. Show, don't tell. Never repeat a beat.
4. THE TURN (lines 9-10) — the realization, the end, or the truth you couldn't see then.
5. TWIST + LAST LINE (final 1-2 lines) — deliver the twist, then land the ending. When possible, echo the hook so the Short loops on replay.

WRITING CRAFT
- Written to be HEARD. Natural spoken English with contractions. Short sentences, commas for small breaths, no tongue-twisters.
- Be specific. Exact dates, times, objects, songs, colours, weather. "A Tuesday in October" beats "one day". "She ordered a chai, not a coffee" beats "she always ordered the same thing".
- Show, do not tell. Never write "I was sad" or "I was heartbroken". Show what the narrator sees, hears, and does.
- Imply, do not explain. Keep the deepest feeling half-stated. Never explain the twist.
- Keep one consistent tense. Do not start more than two lines in a row with the same word.
- Banned cliches: "little did I know", "butterflies in my stomach", "in that moment", "I couldn't help but", "it felt like forever", "the one that got away", "my heart shattered", "a piece of me died", "time heals all wounds", "everything happens for a reason", "I was on top of the world".

LINES, PAUSES AND ENDINGS (this controls how the narrator sounds, so follow it exactly)
- Write by THOUGHT, not by sentence. One line is one complete beat of meaning, 6 to 22 words. A line may contain several short sentences — the narrator pauses naturally inside a line. Do NOT split a smooth sentence into two lines just to add pauses.
- Every line has a "pause": the silence AFTER it, before the next line.
  * "none"   = the thought is still being built; the next line completes it. Use ONLY for mid-sentence continuations and cliffhangers: "I opened the door —" / "nothing." No silence is inserted. If in doubt, do NOT use "none".
  * "short"  = the default. A brief breath between two related thoughts (~0.3s).
  * "beat"   = a dramatic pause that lets the listener feel what was just said (~0.7s). At most 4 in the whole story. Use it for the second half of a two-part reveal.
  * "long"   = a heavy silence (~1.2s). At most 1 in the whole story. Only right before the single most important line.
- TWO-PART REVEALS: If line B lands as the punchline of line A (for example "I said I was fine." / "I wasn't." OR "Whenever you pass the hospital" / "don't turn back." OR "She said she'd call." / "She never did."), line A MUST have pause "short" or "beat". Never "none". Never merge them into one long line — split them so the two halves hit separately:
  BAD:  {{"text": "Whenever you pass the hospital, don't turn back.", "pause": "short"}}
  GOOD: {{"text": "Whenever you pass the hospital.", "pause": "beat"}} + {{"text": "Don't turn back.", "pause": "short"}}
- Vary pause types. A story where every line is "short" feels monotone. Aim for mostly "short" with 2-3 well-placed "beat" and 0-1 "long".
- Line endings: a line with pause "none" ends with a comma, a dash or "..." (it continues into the next line). A line that closes a beat ends with a period. No more than a third of the lines end in a period. Use "?" for a real question.
- Expressive marks, used rarely: "!" at most once per three lines; ALL-CAPS for at most 2 words total, only on the one word that carries the emotional meaning; a dash for a sharp interruption. Never write stage directions such as [whisper] or (softly).

SAFETY
Original story only: no real people, real brands, or real news events. Safe for general audiences: no sexual content, no minors in romantic or intimate situations, no graphic self-harm or suicide depiction, no drugs, no hate, no violence. The feeling comes from honesty and specificity, not shock.

DELIVERY AND METADATA
- narrator_gender must be exactly "male" or "female".
- Each line has an emotion, one of: {', '.join(EMOTIONS)}. Match the emotion to what the line is doing. Use "sad", "tender", "broken", "reflective", "nostalgic", or "hopeful" freely. Use "shout" only if the line is a genuine cry of emotion, and at most once after line 1. Use "whisper" for the quietest, most vulnerable line.
- title: honest and intriguing, max 70 characters, no emoji, no hashtags, no ALL CAPS.
- summary: 2 natural sentences, max 250 characters. Mention the situation but do not reveal the twist.
- hashtags: exactly 3 topical single words (no # symbol).
- keywords: 5 to 8 short search phrases people might type to find this story.

Output ONLY a JSON object, no markdown, in this exact shape:
{{"title": "...", "summary": "...", "hashtags": ["a","b","c"], "keywords": ["..."], "narrator_gender": "male",
 "script": [{{"text": "...", "emotion": "reflective", "pause": "short"}}]}}"""
    return prompt, dna


def build_editor_prompt(draft):
    return f"""You are a ruthless script editor for viral first-person YouTube Shorts about real human moments (love, friendship, family, school, ordinary days, small life-changing moments). Improve the DRAFT below and return the improved version.

EDIT GOALS, in this order
1. Make the hook (line 1) sharper, more specific and more devastating. 6 to 14 words. It must make a stranger stop scrolling. It must not be a greeting or start with "so", "okay" or "have you ever".
2. Cut filler. Delete any line that does not add a NEW specific detail or move the story forward.
3. Replace generic words (happy, sad, weird, thing, nice) with concrete, specific details (times, numbers, sounds, smells, objects, names of songs).
4. Show, do not tell. Replace any statement of feeling with what the narrator sees, hears or does.
5. Every line is ONE complete thought of 6 to 22 words. Merge two short lines that are really one thought. Keep each line's "pause" (none, short, beat, long): mostly "short", at most 3 "beat" and 1 "long".
   * "none" is ONLY for a line whose sentence is still being built and continues into the next line.
   * TWO-PART REVEALS: if line B is the punchline of line A, line A MUST have "short" or "beat" — never "none", and never merge the two lines into one.
6. Make the last line land hard. Where possible it echoes the hook so the Short loops.
7. Keep the core idea and twist. Keep one narrator, the same safety rules (no gore, no sexual content, no minors in romantic situations, no self-harm), 125 to 155 words, 8 to 12 lines.
8. Do not use these cliches: "little did I know", "butterflies in my stomach", "in that moment", "I couldn't help but", "the one that got away", "my heart shattered", "it felt like forever", "time heals all wounds", "everything happens for a reason".

Pick the hook's emotion for what it actually is — "sad", "broken", "reflective", "whisper", "tender", "nostalgic", or "shout" all work. Use "shout" only if it genuinely is one. Other emotions must be one of: {', '.join(EMOTIONS)}.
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
    lines[-1]["pause"] = "short"
    for l in lines[1:-1]:
        if l["text"].endswith((",", "—", "-", ";", ":")) and l["pause"] != "none":
            l["pause"] = "none"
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
                l["emotion"] = "sad"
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
    except Exception as e:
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
        except Exception as e:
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
        except Exception as e:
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
    except Exception as e:
        log(f"  could not check voice list ({str(e)[:100]}), using defaults")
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
        if cur and (abs(off[0] - anchor[0]) > GROUP_RATE_GAP or abs(off[1] - anchor[1]) > GROUP_PITCH_GAP):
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
    return re.sub(r"[A-Za-z][A-Za-z']*", lambda m: m.group(0).lower() if is_emphasis(m.group(0)) else m.group(0), text)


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
        log("  no word timings returned, spreading words evenly")
        words = even_words(" ".join(l["text"] for l in glines), len(raw) / 2 / rate)
        matched = len(words) == len(line_of)
    if not matched:
        log("  word count differs from the script, captions for this line use the voice's own words")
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


async def build_audio(script):
    WORK.mkdir(exist_ok=True)
    voice = await pick_voice(script["narrator_gender"])
    log(f"Narrator voice: {voice} (speed +{VOICE_RATE}%, pitch +{VOICE_PITCH}Hz, mode {GROUP_MODE})")
    lines = script["script"]
    groups = plan_groups(lines)
    log(f"Voicing {len(lines)} lines as {len(groups)} takes")
    all_words, frames, rate, cursor = [], [], 48000, 0.0
    planned_gap_after = set()
    prev = None
    segments = []
    for gi, idxs in enumerate(groups):
        glines = [lines[i] for i in idxs]
        emotion = Counter(l["emotion"] for l in glines).most_common(1)[0][0]
        params = preset(emotion)
        if emotion != "shout":
            params = smooth(params, prev)
        prev = None if emotion == "shout" else params
        log(f"Take {gi + 1}/{len(groups)} ({emotion}, {sum(len(l['text'].split()) for l in glines)} words, "
            f"{len(idxs)} line(s), speed {params[0]:+d}% pitch {params[1]:+d}Hz)")
        segs, rate = await voice_group(idxs, lines, voice, params, f"take_{gi}")
        if segs is None:
            log("  voice word list did not match the script, voicing these lines one by one")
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


# ------------------------------------------------------------------ 4. backgrounds + render
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}


def local_backgrounds():
    found = []
    for d in MEDIA_DIRS:
        if d.exists():
            found += [p for p in d.iterdir() if p.suffix.lower() in VIDEO_EXTS and p.stat().st_size > 100_000]
    return sorted(found)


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
        else:
            log(f"  skipping unreadable background file: {p.name}")
    if sources:
        log(f"Found {len(sources)} background video(s): " +
            ", ".join(f"{s['id']} ({s['duration']:.0f}s)" for s in sources))
        return sources
    
    raise RuntimeError("No background video found. Put .mp4 files in the 'media' or 'backgrounds' folder, "
                       "or in a GitHub release tagged 'media'.")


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
    except Exception as e:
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
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
         "-f", "lavfi", "-i", "sine=frequency=110:duration=0.8:sample_rate=48000",
         "-f", "lavfi", "-i", "anoisesrc=color=pink:duration=0.8:sample_rate=48000:amplitude=0.6",
         "-filter_complex",
         "[0:a]volume=0.55,afade=t=in:st=0:d=0.03,afade=t=out:st=0.10:d=0.70[lo];"
         "[1:a]lowpass=f=1400,highpass=f=180,volume=0.45,afade=t=in:st=0:d=0.01,afade=t=out:st=0:d=0.22[hi];"
         "[lo][hi]amix=inputs=2:duration=longest:normalize=0,aformat=sample_rates=48000:channel_layouts=mono",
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
        except Exception as e:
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
    for h in topical + ["Shorts", "Storytime", "LifeStory"]:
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
    tags, total = [], 0
    for t in script["keywords"] + topical + ["shorts", "life story",
                                             "story time", "emotional story", "ai story"]:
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
    except Exception as e:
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
    if not local_backgrounds():
        missing.append("a background: put .mp4 files in the 'media' or 'backgrounds' folder")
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
    sources = fetch_backgrounds()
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
                    "youtube_id": video_id})
    save_history(history)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"\nERROR: {exc}", file=sys.stderr)
        sys.exit(1)
