"""AI Shorts factory (single-narrator horror / town-lore stories).

Flow: LLM story -> Edge TTS (word timings) -> ASS captions -> FFmpeg render -> YouTube upload.
All settings come from environment variables (GitHub Secrets / workflow inputs).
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
from pathlib import Path

import requests

# ------------------------------------------------------------------ settings
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
PEXELS_API_KEY = os.getenv("PEXELS_API_KEY", "")
YT_CLIENT_ID = os.getenv("YOUTUBE_CLIENT_ID", "")
YT_CLIENT_SECRET = os.getenv("YOUTUBE_CLIENT_SECRET", "")
YT_REFRESH_TOKEN = os.getenv("YOUTUBE_REFRESH_TOKEN", "")

# Model names change often. Override with GEMINI_MODEL / GROQ_MODEL if needed.
GEMINI_MODELS = [os.getenv("GEMINI_MODEL")] if os.getenv("GEMINI_MODEL") else [
    "gemini-flash-latest", "gemini-3-flash-preview"]
GROQ_MODELS = [os.getenv("GROQ_MODEL")] if os.getenv("GROQ_MODEL") else [
    "openai/gpt-oss-120b", "qwen/qwen3.6-27b"]

PRIVACY = (os.getenv("PRIVACY") or "private").strip().lower()  # private|unlisted|public
DRY_RUN = (os.getenv("DRY_RUN") or "false").strip().lower() == "true"
DISCLOSE_SYNTHETIC = (os.getenv("DISCLOSE_SYNTHETIC") or "true").strip().lower() == "true"

WORK = Path("work")
STATE = Path("state/history.json")
FONT_DIR = "fonts"
GAP = 0.18        # seconds of silence between lines
TAIL = 0.45       # seconds of silence at the end
MIN_WORDS, MAX_WORDS = 70, 170
MIN_SECONDS, MAX_SECONDS = 20.0, 75.0


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


# ------------------------------------------------------------------ story DNA
GENRES = ["creepy town lore", "unwritten town rules", "paranormal horror", "unsettling mystery",
          "liminal space", "cursed object", "doppelganger", "strange neighbor", "night shift horror",
          "abandoned place", "haunted house rules", "something wrong with the family"]
SETTINGS = ["a small town where everyone follows strange rules", "a night shift at a lonely gas station",
            "an apartment building with one floor too many", "a quiet forest campsite",
            "an empty school at night", "a new house with a locked room",
            "a road trip through a town missing from the map", "a hotel with one rule for guests",
            "a grandmother's house with unwritten rules", "a night bus that never stops"]
HOOK_STYLES = [
    "In this town, you are never allowed to <a specific, strange thing>.",
    "Rule number one: <a specific, strange rule>.",
    "I found a note taped inside my front door. It said <a short, specific message>.",
    "They told me never to look at <a specific, strange thing>.",
    "I should never have moved to <a made-up town name>.",
    "If you ever hear <a specific sound>, do not <a specific action>.",
    "A calm, normal sentence that is quietly wrong.",
]
TWISTS = ["the narrator realizes they have already broken the last rule",
          "the narrator is the thing the rules are meant to keep out",
          "the helpful neighbor is the real threat",
          "the narrator has been here before and forgot",
          "the rules were written by the narrator",
          "the final rule is revealed to be a lie",
          "the town was never empty; it was waiting",
          "something has been copying the narrator's voice"]
ENDINGS = ["a chilling last line that echoes the first line", "an unanswered question",
           "a quiet instruction to the viewer", "an abrupt stop mid-thought"]
EMOTIONS = ["neutral", "nervous", "sad", "shocked", "whisper", "ominous"]
OK_LABELS = {"rule", "rules", "note", "warning", "sign", "update", "reminder", "remember", "important",
             "caution", "tip", "fact", "day", "night", "step", "number", "last", "first", "second", "third"}

# Small, gentle voice shaping. Edge TTS cannot act; it can only speed up, slow down and shift pitch.
EMOTION_SETTINGS = {
    "neutral": {"rate": "+0%", "pitch": "+0Hz", "volume": "+0%"},
    "angry": {"rate": "+8%", "pitch": "-4Hz", "volume": "+12%"},
    "nervous": {"rate": "+12%", "pitch": "+4Hz", "volume": "+0%"},
    "sad": {"rate": "-12%", "pitch": "-6Hz", "volume": "-5%"},
    "shocked": {"rate": "+4%", "pitch": "+8Hz", "volume": "+8%"},
    "happy": {"rate": "+6%", "pitch": "+4Hz", "volume": "+4%"},
    "whisper": {"rate": "-8%", "pitch": "-2Hz", "volume": "-25%"},
    "ominous": {"rate": "-8%", "pitch": "-6Hz", "volume": "+0%"},
}

MALE_VOICES = ["en-US-GuyNeural", "en-US-ChristopherNeural", "en-US-EricNeural",
               "en-US-RogerNeural", "en-US-SteffanNeural", "en-US-AndrewNeural", "en-US-BrianNeural"]
FEMALE_VOICES = ["en-US-JennyNeural", "en-US-AriaNeural", "en-US-MichelleNeural",
                 "en-US-AvaNeural", "en-US-EmmaNeural"]

BLOCKLIST = re.compile(
    r"\b(suicide|kill myself|self[- ]harm|rape|raped|molest\w*|porn\w*|nude|naked|sexual\w*|"
    r"cocaine|heroin|meth|terroris\w*|bomb|nazi|child abuse|gore|gory|dismember\w*|mutilat\w*|"
    r"decapitat\w*|beheaded|tortur\w*)\b", re.I)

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


# ------------------------------------------------------------------ 1. script
def build_prompt(recent_titles):
    dna = {"genre": random.choice(GENRES), "setting": random.choice(SETTINGS),
           "hook": random.choice(HOOK_STYLES), "twist": random.choice(TWISTS),
           "ending": random.choice(ENDINGS)}
    avoid = "; ".join(recent_titles[-15:]) or "none yet"
    return f"""You are a viral short-form horror and mystery scriptwriter for YouTube Shorts. Write ONE original fictional story told by a SINGLE narrator speaking to the viewer. It is a monologue: one person describing a scary or unsettling experience in first person (I, me, my). The narrator may also say "you" when explaining rules or warning the viewer. There are NO other speakers, no back-and-forth dialogue and no speaker names before lines.

STORY DNA
- Genre: {dna['genre']}
- Setting: {dna['setting']}
- Opening line pattern: {dna['hook']}
- Twist: {dna['twist']}
- Ending: {dna['ending']}
- Do NOT reuse the topics of these recent titles: {avoid}

RULES
1. The first line is the hook and follows the opening line pattern. Fill in the angle-bracket parts with specific, strange details. Never leave placeholders and never end the first line with "...". No greetings such as "hey guys".
2. Every line is under 15 words. Total length 100 to 130 words. 8 to 12 lines.
3. Build tension: a new unsettling detail or realization every 2 to 3 lines.
4. Finish with the twist and the ending style above.
5. Use punctuation for tone: ? for confusion, ! for sudden fear, ... for a pause.
6. Original story only. No real people, real brands or real news events.
7. Safe for general audiences: no sexual content, no children or minors in danger, no graphic violence or gore, no self-harm, no drugs, no hate. The fear comes from atmosphere and the unknown.
8. narrator_gender must be exactly "male" or "female".
9. Each line has an emotion, one of: {', '.join(EMOTIONS)}.
10. title: honest and intriguing, max 70 characters, no emoji, no hashtags, no ALL CAPS.
11. summary: 2 natural sentences, max 250 characters, mention the genre and the main situation, do not reveal the twist.
12. hashtags: exactly 3 topical single words (no # symbol).
13. keywords: 5 to 8 short search phrases people might type to find this story.

Output ONLY a JSON object, no markdown, in this exact shape:
{{"title": "...", "summary": "...", "hashtags": ["a","b","c"], "keywords": ["..."], "narrator_gender": "male",
 "script": [{{"text": "...", "emotion": "ominous"}}]}}"""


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
    t = re.sub(r"[\U00010000-\U0010ffff]", "", str(t))       # emoji
    t = re.sub(r"[*_#`~<>{}\\|\[\]]", "", t)                 # markdown / ASS-breaking characters
    return re.sub(r"\s+", " ", t).strip()


def validate_script(d, recent_titles):
    """Return a cleaned single-narrator script dict or raise ValueError."""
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
        if not text or len(text) > 220:
            raise ValueError("bad script line")
        label = re.match(r"^([A-Z][a-z]{1,14}):\s", text)   # e.g. "Mia: ..." (but "Rule two: ..." is fine)
        if label and label.group(1).lower() not in OK_LABELS:
            raise ValueError("line starts with a speaker label (must be one narrator)")
        lines.append({"text": text, "emotion": emo if emo in EMOTIONS else "neutral"})
    if not 6 <= len(lines) <= 20:
        raise ValueError("line count out of range")
    if lines[0]["text"].endswith("...") and len(lines[0]["text"].split()) <= 8:
        raise ValueError("hook line left unfinished")
    n_words = sum(len(l["text"].split()) for l in lines)
    if not MIN_WORDS <= n_words <= MAX_WORDS:
        raise ValueError(f"word count {n_words} out of range")
    blob = " ".join([title] + [l["text"] for l in lines] + [str(d.get("summary", ""))])
    if BLOCKLIST.search(blob):
        raise ValueError("blocked word found")
    if too_similar(title, recent_titles):
        raise ValueError("too similar to a recent title")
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
    if r.status_code == 400:            # some models reject JSON mode: retry without it
        body.pop("response_format")
        r = requests.post(url, headers=headers, json=body, timeout=90)
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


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
            prompt = build_prompt(recent)
            raw = call_gemini(prompt, model) if provider == "gemini" else call_groq(prompt, model)
            script = validate_script(extract_json(raw), recent)
            log(f"Story ok: {script['title']}")
            return script
        except Exception as e:  # noqa: BLE001 - we want to retry on anything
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


async def tts_line(text, voice, emotion, out_mp3):
    import edge_tts
    s = EMOTION_SETTINGS.get(emotion, EMOTION_SETTINGS["neutral"])
    last = None
    for attempt in range(4):
        try:
            com = edge_tts.Communicate(text, voice, rate=s["rate"], pitch=s["pitch"],
                                       volume=s["volume"], boundary="WordBoundary")
            words, got_audio = [], False
            with open(out_mp3, "wb") as f:
                async for ch in com.stream():
                    if ch["type"] == "audio":
                        f.write(ch["data"])
                        got_audio = True
                    elif ch["type"] == "WordBoundary":
                        # offset/duration are in 100-nanosecond ticks -> seconds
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


async def build_audio(script):
    """Returns (words, total_seconds). Writes work/voiceover.wav. One narrator, one voice."""
    WORK.mkdir(exist_ok=True)
    voice = await pick_voice(script["narrator_gender"])
    log(f"Narrator voice: {voice}")
    all_words, frames, rate, cursor = [], [], 48000, 0.0
    for i, ln in enumerate(script["script"]):
        log(f"Voice line {i + 1}/{len(script['script'])} ({ln['emotion']})")
        mp3, wav = WORK / f"line_{i}.mp3", WORK / f"line_{i}.wav"
        words = await tts_line(ln["text"], voice, ln["emotion"], mp3)
        mp3_to_wav(mp3, wav)
        with wave.open(str(wav), "rb") as w:
            rate = w.getframerate()
            data = w.readframes(w.getnframes())
            dur = w.getnframes() / rate
        words = [(t.strip(), s, d) for t, s, d in words if re.search(r"\w", t)]
        if not words:
            log("  no word timings returned, spreading words evenly")
            words = even_words(ln["text"], dur)
        for t, s, d in words:
            start = cursor + min(s, dur)
            end = cursor + min(s + d, dur)
            all_words.append({"word": t, "start": start, "end": max(end, start + 0.05),
                              "line": i, "speaker": 0})
        frames.append(data)
        cursor += dur
        frames.append(b"\x00" * (int(GAP * rate) * 2))
        cursor += GAP
    frames.append(b"\x00" * (int(TAIL * rate) * 2))
    cursor += TAIL
    with wave.open(str(WORK / "voiceover.wav"), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(b"".join(frames))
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
SPEAKER_COLORS = ["&H00FFFF&", "&HFFFF00&", "&HB469FF&"]  # yellow, cyan, pink (BGR order)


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
                parts.append(f"{{\\c{color}}}{txt}{{\\c&HFFFFFF&}}" if wj == wi else txt)
            pop = "{\\fscx88\\fscy88\\t(0,90,\\fscx100\\fscy100)}" if wi == 0 else ""
            lines.append(f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Default,,0,0,0,,{pop}{' '.join(parts)}\n")
    Path(path).write_text("".join(lines), encoding="utf-8")


# ------------------------------------------------------------------ 4. background + render
def fetch_pexels(used_ids):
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
            path = WORK / "bg.mp4"
            log(f"Downloading background '{q}' (Pexels id {v['id']})")
            try:
                with requests.get(f["link"], stream=True, timeout=60) as resp:
                    resp.raise_for_status()
                    with open(path, "wb") as out:
                        for chunk in resp.iter_content(1 << 20):
                            out.write(chunk)
            except Exception as e:  # noqa: BLE001
                log(f"  download failed: {str(e)[:120]}")
                continue
            if path.stat().st_size > 200_000:
                return {"id": v["id"], "duration": float(v["duration"]), "path": path}
    raise RuntimeError("Could not download a background video from Pexels.")


VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}


def local_backgrounds():
    d = Path("backgrounds")
    if not d.exists():
        return []
    return sorted(p for p in d.iterdir() if p.suffix.lower() in VIDEO_EXTS and p.stat().st_size > 100_000)


def probe_duration(path):
    """Seconds of video, or None if the file is unreadable or has no video."""
    try:
        out = run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                   "-show_entries", "stream=codec_type:format=duration", "-of", "json", str(path)])
        info = json.loads(out)
        dur = float(info["format"]["duration"])
        return dur if info.get("streams") and dur > 3 else None
    except Exception:  # noqa: BLE001
        return None


def fetch_background(used):
    files = local_backgrounds()
    random.shuffle(files)
    ordered = [p for p in files if p.name not in used] + [p for p in files if p.name in used]
    for p in ordered:
        dur = probe_duration(p)
        if dur:
            log(f"Using your background: {p.name} ({dur:.0f}s)")
            return {"id": p.name, "duration": dur, "path": p, "source": "local"}
        log(f"  skipping unreadable background file: {p.name}")
    if PEXELS_API_KEY:
        log("No usable files in the backgrounds folder, using Pexels stock footage")
        bg = fetch_pexels(used)
        bg["source"] = "pexels"
        return bg
    raise RuntimeError("No background video found. Add videos to the backgrounds folder "
                       "(or a release named backgrounds) or add a PEXELS_API_KEY secret.")


def render(bg, duration):
    start = 0.0
    if bg["duration"] - duration > 2:
        start = round(random.uniform(0, bg["duration"] - duration - 1), 2)
    vf = ("scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,fps=30,setsar=1,"
          f"subtitles=work/captions.ass:fontsdir={FONT_DIR}")
    out = WORK / "final.mp4"
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
           "-stream_loop", "-1", "-ss", str(start), "-i", str(bg["path"]),
           "-i", str(WORK / "voiceover.wav"),
           "-map", "0:v:0", "-map", "1:a:0", "-vf", vf,
           "-af", "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000",
           "-t", f"{duration:.2f}",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
           "-profile:v", "high", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)]
    log("Rendering video with FFmpeg")
    run(cmd)
    return out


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
def build_metadata(script, bg=None):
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
    if bg and bg.get("source") == "pexels":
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
    body = {
        "snippet": {"title": meta["title"], "description": meta["description"], "tags": meta["tags"],
                    "categoryId": "24", "defaultLanguage": "en", "defaultAudioLanguage": "en"},
        "status": {"privacyStatus": PRIVACY, "selfDeclaredMadeForKids": False,
                   "containsSyntheticMedia": DISCLOSE_SYNTHETIC},
        "paidProductPlacementDetails": {"hasPaidProductPlacement": False},
    }
    for parts in ("snippet,status,paidProductPlacementDetails", "snippet,status"):
        b = dict(body)
        if "paidProductPlacementDetails" not in parts:
            b.pop("paidProductPlacementDetails")
        media = MediaFileUpload(str(path), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
        req = youtube.videos().insert(part=parts, body=b, media_body=media)
        try:
            log(f"Uploading to YouTube as {PRIVACY} (parts: {parts})")
            resp = None
            while resp is None:
                _, resp = req.next_chunk(num_retries=5)
            return resp["id"]
        except HttpError as e:
            if e.resp.status == 400 and "paidProductPlacementDetails" in parts:
                log("  YouTube rejected the paid-placement field, retrying without it")
                continue
            raise
    raise RuntimeError("Upload failed")


# ------------------------------------------------------------------ main
def check_settings():
    missing = []
    if not (GEMINI_API_KEY or GROQ_API_KEY):
        missing.append("GEMINI_API_KEY (or GROQ_API_KEY)")
    if not local_backgrounds() and not PEXELS_API_KEY:
        missing.append("a background: upload videos to the backgrounds folder or add PEXELS_API_KEY")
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
    bg = fetch_background({h.get("background") or h.get("pexels_id") for h in history})
    final = render(bg, total)
    qa_check(final, total)
    meta = build_metadata(script, bg)
    (WORK / "metadata.json").write_text(json.dumps(meta, indent=1))
    log(f"Title: {meta['title']}")
    if DRY_RUN:
        log("DRY RUN: skipping upload. Download final.mp4 from the run's Artifacts.")
        return
    video_id = upload(get_youtube(), final, meta)
    log(f"Uploaded: https://youtube.com/shorts/{video_id}")
    history.append({"date": time.strftime("%Y-%m-%d"), "title": script["title"],
                    "background": bg["id"], "youtube_id": video_id})
    save_history(history)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        print(f"\nERROR: {exc}", file=sys.stderr)
        sys.exit(1)
