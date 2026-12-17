"""Story engine for Shorts Factory: speaker-first prompt, delivery values, warn-only lint.

Install: put this file next to main.py, then add this ONE line in main.py
just above  if __name__ == "__main__":

    import story_engine; story_engine.install(sys.modules[__name__])

No new LLM calls. The JSON contract (title, script[text, emotion, pause]) is unchanged.
"""
import json
import random
import re

POVS = ["telling what happened to you (I, me, my)"] * 4 + [
    "telling what happened to someone you know (my cousin, my friend), as you saw it"]

LISTENERS = ["your closest friend on a late phone call", "a coworker on a break",
             "your cousin in the kitchen", "a friend on the ride home",
             "your sibling while you both should be asleep"]

TERRITORIES = ["a friend group", "family at home", "a brother or sister", "school", "a first job",
               "money between people", "a group chat", "neighbours", "food", "a commute",
               "a birthday or holiday", "a roommate", "dating between adults"]
SHAPES = ["you misread what was going on",
          "you did something small and wrong, and it came out",
          "something unfair happened and you had to decide whether to say it",
          "someone did a quiet kind thing you did not expect",
          "an awkward moment that kept getting worse",
          "you found out something you were not supposed to",
          "you tried to help and made it worse",
          "someone finally said the thing everyone was avoiding"]
TONES = ["funny", "awkward", "warm", "it stings", "petty and a bit funny", "quietly sad"]

DELIVERY = {"neutral": (0, 0, 0), "quick": (9, 1, 0), "slow": (-10, -2, -3)}

MALE = ["en-US-AndrewMultilingualNeural", "en-US-BrianMultilingualNeural", "en-US-AndrewNeural"]
FEMALE = ["en-US-AvaMultilingualNeural", "en-US-EmmaMultilingualNeural", "en-US-AvaNeural"]

SCHEMA = {
    "plan": {"event": "", "want": "", "obstacle": "", "question": "",
             "held_back": "", "why_tell": "", "last_line": ""},
    "title": "", "summary": "", "hashtags": ["", "", ""], "keywords": [""],
    "narrator_gender": "",
    "script": [{"text": "", "emotion": "neutral", "pause": "short"}],
}

PROMPT = """You are not writing. You are one person telling @LISTENER@ about something that happened, and you still think about it. A text-to-speech voice that cannot act will read your words.

TODAY
Narrator: @GENDER@, @POV@
Part of life: @TERRITORY@
What kind of thing happened: @SHAPE@
How it feels: @TONE@
Already told, so pick a different event: @AVOID@

STEP 1: fill in "plan" before writing any line
event: one thing that happened, in one flat sentence. Believable, but odd enough to tell someone.
want: what the narrator wanted
obstacle: what got in the way
question: what the listener will wonder after line 1
held_back: one fact saved for late in the story
why_tell: why it still matters to the narrator
last_line: an action or spoken line that answers the question or flips it

STEP 2: write the script from the plan
1. Line 1 drops the listener into the odd part. Under 12 words. No greeting, do not start with "so".
2. By line 3 we know who is involved and where.
3. Each thing happens because of, or in spite of, the thing before.
4. The narrator's reaction comes out in plain talk ("and I'm just standing there"), most of all right before the big moment.
5. The narrator is a bit wrong or awkward too.
6. Two to four spoken lines. People dodge, ask small things, answer short. Use "I said", "she goes", "he was like" so it is always clear who is talking.
7. One or two ordinary details that change what happens.
8. Reveal held_back late. Stop on last_line. No lesson, no summing up.

HOW IT SOUNDS
The voice cannot act, so the words carry the feeling. Understate: big things in small words. Everyday words, contractions, uneven sentence lengths. No similes, no metaphors, objects do not feel things.

DELIVERY
emotion: "neutral" for most lines, "quick" when flustered or rambling, "slow" for at most 3 lines that should sink in.
pause is the silence AFTER a line: "none" runs straight into the next line (use it for run-on talk), "short" is normal, "beat" goes on the line BEFORE a reveal, at most 2 times.
Punctuate the way you would say it. The voice follows commas and question marks.

LIMITS
110 to 160 words, 10 to 18 lines, at most 18 words per line. Everyone is fictional. Romance only between adults. Nothing sexual or violent, nothing about self-harm, no real people or brands.

BEFORE YOU ANSWER
Reread each line. Fix it if nobody would say it out loud, if cutting it changes nothing, if it sounds like a quote, or if line 1 gives away the ending.

title: plain and specific, under 60 characters, does not give away the ending.
narrator_gender must be "@GENDER@".@RETRY@

Return only JSON in this shape:
@SCHEMA@"""

_last_error = [""]


def _fresh(pool, used):
    return random.choice([x for x in pool if x not in used] or pool)


def build_prompt(recent_titles, history):
    territory = _fresh(TERRITORIES, [h.get("genre") for h in history[-7:]])
    shape = _fresh(SHAPES, [h.get("format") for h in history[-5:]])
    tone = _fresh(TONES, [h.get("twist") for h in history[-3:]])
    pov = random.choice(POVS)
    gender = random.choice(["male", "female"])
    told = [h.get("script_preview", "")[:90] for h in history[-20:] if h.get("script_preview")]
    avoid = " | ".join(told + list(recent_titles[-15:])) or "nothing yet"
    retry = ""
    if _last_error[0]:
        retry = f"\nYour last attempt was rejected: {_last_error[0]}. Fix that."
        _last_error[0] = ""
    values = {"LISTENER": random.choice(LISTENERS), "GENDER": gender, "POV": pov,
              "TERRITORY": territory, "SHAPE": shape, "TONE": tone,
              "SCHEMA": json.dumps(SCHEMA), "RETRY": retry}
    text = PROMPT
    for key, val in values.items():
        text = text.replace(f"@{key}@", val)
    text = text.replace("@AVOID@", avoid)
    dna = {"perspective": pov, "genre": territory, "setting": None,
           "format": shape, "twist": tone}
    return text, dna


POETIC = re.compile(r"\b(silence|echo\w*|shadows?|weight|whisper\w*|ache[sd]?|fade[sd]?|forever|"
                    r"ghosts?|heartbeat|somewhere between)\b", re.I)
SIMILE = re.compile(r"\b(like (a|an|the) \w+ (of|that)|as if the)\b", re.I)
SLOGAN = re.compile(r"\b(wasn't|not) [^.?!]{1,50}[.,;] ?(it|that) was\b", re.I)
STIFF = re.compile(r"\b(did not|do not|was not|could not|would not|I am|it is)\b")
LESSON = re.compile(r"\b(sometimes|i learned|i reali[sz]ed|the truth is|that's when i knew|some people)\b", re.I)


def lint(script):
    """Return warnings. Never blocks a video."""
    lines = [l["text"].replace("\u2019", "'") for l in script["script"]]
    notes = []
    for i, text in enumerate(lines, 1):
        for name, rx in (("poetic word", POETIC), ("simile", SIMILE),
                         ("slogan contrast", SLOGAN), ("stiff wording", STIFF)):
            if rx.search(text):
                notes.append(f"line {i} {name}: {text}")
    if len(lines[0].split()) > 12:
        notes.append("hook longer than 12 words")
    if LESSON.search(lines[-1]):
        notes.append("last line sounds like a lesson")
    if not any(re.search(r'["\u201c]|\b(said|goes|was like|asked)\b', t, re.I) for t in lines):
        notes.append("no spoken dialogue")
    return notes


def install(m):
    """Patch the running main.py module."""
    m.build_prompt = build_prompt
    m.EMOTION_OFFSETS.update(DELIVERY)
    m.EMOTIONS.extend(e for e in DELIVERY if e not in m.EMOTIONS)
    m.MAX_RATE_STEP = 20
    m.PAUSES.update({"short": 0.22 * m.PAUSE_SCALE, "beat": 0.60 * m.PAUSE_SCALE})
    m.MALE_VOICES[:] = MALE
    m.FEMALE_VOICES[:] = FEMALE

    validate, warn, audio = m.validate_script, m.log_warnings, m.build_audio

    def validate_script(d, recent_titles):
        try:
            return validate(d, recent_titles)
        except ValueError as e:
            _last_error[0] = str(e)[:120]
            raise

    def log_warnings(script):
        warn(script)
        for note in lint(script):
            m.log(f"  warn: {note}")

    async def build_audio(script, history):
        words, total = await audio(script, history)
        m.log(f"Pace: {len(words) / total * 60:.0f} words per minute, {total:.1f}s")
        return words, total

    m.validate_script = validate_script
    m.log_warnings = log_warnings
    m.build_audio = build_audio
