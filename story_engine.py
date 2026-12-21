"""Drop-in replacement for story_engine.py. Ranked fallback, dead-model skip, diagnostics, strict gate."""
import json, os, random, re, time, unicodedata
from story_data import FORMULAS, HOOKS, ARCHITECTURES, ENDINGS, VOICES
from story_checks import norm, gate, slop_report, GREETING

POVS = ["telling what happened to you (I, me, my)"] * 4 + [
    "telling what happened to someone you know, as you saw it (I was there)"]
LISTENERS = ["your closest friend on a late phone call", "a coworker on a break",
             "your cousin in the kitchen", "a friend on the ride home",
             "your sibling while you both should be asleep"]
TERRITORIES = ["a friend group", "family at home", "a brother or sister", "school",
               "a first job", "money between people", "a group chat", "neighbours",
               "food", "a commute", "a birthday or holiday", "a roommate",
               "dating between adults"]
DELIVERY = {"neutral": (0, 0, 0), "quick": (9, 1, 0), "slow": (-10, -2, -3)}
MALE = ["en-US-AndrewMultilingualNeural", "en-US-BrianMultilingualNeural", "en-US-AndrewNeural"]
FEMALE = ["en-US-AvaMultilingualNeural", "en-US-EmmaMultilingualNeural", "en-US-AvaNeural"]
WORDS = tuple(int(x) for x in os.getenv("STORY_WORDS", "130-170").split("-"))
GATE_MODE = os.getenv("STORY_GATE", "shadow")

WINDOWS = {"territory": 7, "formula": 10, "family": 2, "tone": 2,
           "architecture": 3, "hook": 8, "ending": 2, "voice": 3}
LEGACY = {"territory": "genre", "tone": "twist"}

def _h(entry, key):
    nested = entry.get("dna") or {}
    for k in (key, LEGACY.get(key)):
        if k and (nested.get(k) or (k != "voice" and entry.get(k))):
            return nested.get(k) or entry.get(k)
    return None

def _weight(history, key, value, k=8, min_n=8):
    scored = [h for h in history[-90:] if isinstance(h.get("avp"), (int, float))]
    mine = [h["avp"] for h in scored if _h(h, key) == value]
    if len(mine) < min_n: return 1.0
    overall = sum(h["avp"] for h in scored) / len(scored)
    shrunk = (sum(mine) + k * overall) / (len(mine) + k)
    return min(1.6, max(0.6, 1 + (shrunk - overall) / 20))

def _pick(pool, history, key, base=None):
    used = {_h(h, key) for h in history[-WINDOWS[key]:]}
    options = [x for x in pool if x not in used] or list(pool)
    w = [(base or {}).get(x, 1.0) * _weight(history, key, x) for x in options]
    return random.choices(options, weights=w)[0]

def sample_dna(history):
    used_fam = {_h(h, "family") for h in history[-WINDOWS["family"]:]}
    pool = [f for f, v in FORMULAS.items() if v[0] not in used_fam] or list(FORMULAS)
    formula = _pick(pool, history, "formula")
    family, shape, tones = FORMULAS[formula][:3]
    tone = _pick(tones, history, "tone")
    arch = _pick([a for a, v in ARCHITECTURES.items() if family in v["families"]],
                 history, "architecture", base={"straight": 3.0})
    hook = _pick([h for h, v in HOOKS.items() if family in v[2]], history, "hook")
    ending = _pick(ARCHITECTURES[arch]["endings"], history, "ending")
    voice = _pick([v for v, x in VOICES.items() if tone in x[0]] or list(VOICES), history, "voice")
    territory = _pick(TERRITORIES, history, "territory")
    gender = random.choice(["male", "female"])
    pov = random.choice(POVS)
    return {"formula": formula, "family": family, "architecture": arch, "hook": hook,
            "ending": ending, "voice": voice, "tone": tone, "territory": territory,
            "gender": gender, "pov": pov, "listener": random.choice(LISTENERS),
            "target_words": list(WORDS),
            "perspective": pov, "genre": territory, "setting": None, "format": shape, "twist": tone}

SCHEMA = {
  "plan": {"event": "", "want": "", "obstacle": "", "wrong_belief": "", "question": "",
           "anchor_object": "", "held_back": "", "what_it_changes": "", "last_line": ""},
  "narrator_gender": "",
  "script": [{"beat": "", "text": "", "emotion": "neutral", "pause": "short"}],
  "title": "", "summary": "", "viewer_question": "", "hashtags": ["", "", ""], "keywords": [""],
}

PROMPT = """You are one person telling @LISTENER@ about something that happened. A text-to-speech voice with almost no acting range will read your words, so the words have to do the work.

THIS STORY
Narrator: @GENDER@, @POV@
Mood: @TONE@. @VOICE@
Part of life: @TERRITORY@
What happens: @FORMULA@
Already told, pick something clearly different: @AVOID@

STEP 1. Fill "plan" before writing any line.
event: what happened, one flat sentence, believable but odd enough to repeat
want, obstacle: what you wanted and what got in the way
wrong_belief: what you thought was going on
question: what the listener wonders after line 1
anchor_object: one ordinary thing, one or two words
held_back: one fact you save for late
what_it_changes: which earlier moment means something else once held_back is out
last_line: an action or a spoken line

STEP 2. Write the script in these beats, in order, and put the beat name on every line.
@BEATS@
Line 1: @HOOK@ Under 12 words, no greeting.
Ending: @ENDING@

TELLING IT
- Mention anchor_object early, in passing, as if it doesn't matter. Bring it back when held_back comes out.
- Each thing happens because of, or in spite of, the thing before.
- Hold on to wrong_belief until the turn. Say what you did, not what you know now.
- You were a bit wrong or awkward too.

TALKING
- @TURNS@ spoken lines. Name the speaker before the words: she goes, "..." / I'm like, "..."
- People answer sideways, cut each other off, repeat a word, leave things unsaid. At least one reply is under five words.

SOUND
- Everyday words and contractions. Say what you did or saw, not what you felt.
  written: I felt a wave of guilt.
  said: I couldn't even look at her.
  written: She explained that she had not wanted to worry me.
  said: She goes, "You'd have made a face."
- Mix lengths hard: some sentences three words, some fifteen.
- Commas where you'd breathe. No dashes, semicolons, brackets, ellipses or capitals for stress.

DELIVERY
emotion: "neutral" for most lines, "quick" for flustered run-ons, "slow" for at most 3 late lines.
pause is the silence AFTER a line: "none" runs on, "short" is normal, "beat" goes on the line just before the reveal and at most one other.

LIMITS
@LO@ to @HI@ words, 10 to 18 lines, at most 18 words a line. Everyone is fictional. Romance only between adults. Nothing sexual or violent, nothing about self-harm, no real people or brands.

BEFORE YOU ANSWER
Say each line out loud in your head. Cut any line that changes nothing. Rewrite any line that sounds written. Check that line 1 doesn't give away held_back.

Then write title (under 60 characters, names what went wrong, not how it ended), summary (one sentence, no ending) and viewer_question (a question with two fair answers, about a choice in this story, under 15 words, never asking people to comment). narrator_gender is "@GENDER@".@RETRY@

Return only JSON, keys in this order:
@SCHEMA@"""

def render_prompt(dna, history, feedback="", draft=None):
    arch = ARCHITECTURES[dna["architecture"]]
    lo, hi = dna["target_words"]
    mid = (lo + hi) // 2
    beats = "\n".join(f"- {k} (about {round(mid*p/100)} words): {d}" for k, p, d in arch["beats"])
    used = [_h(h, "event") or h.get("title", "") for h in history[-12:]]
    retry = ""
    if feedback:
        retry = f"\n\nYour last draft was rejected: {feedback}. Keep the same event and fix only that."
        if draft: retry += "\nRejected draft:\n" + json.dumps(draft, ensure_ascii=False)
    values = {"LISTENER": dna["listener"], "GENDER": dna["gender"], "POV": dna["pov"],
              "TONE": dna["tone"], "VOICE": VOICES[dna["voice"]][1], "TERRITORY": dna["territory"],
              "FORMULA": FORMULAS[dna["formula"]][4], "BEATS": beats, "HOOK": HOOKS[dna["hook"]][1],
              "ENDING": ENDINGS[dna["ending"]], "TURNS": f"{arch['turns'][0]} to {arch['turns'][1]}",
              "LO": str(lo), "HI": str(hi), "SCHEMA": json.dumps(SCHEMA),
              "AVOID": " | ".join(u[:60] for u in used if u) or "nothing yet", "RETRY": retry}
    return re.sub(r"@([A-Z]+)@", lambda m: values.get(m.group(1), m.group(0)), PROMPT)

def build_prompt(recent_titles, history):
    dna = sample_dna(history)
    return render_prompt(dna, history), dna

def _cap_delivery(lines):
    slow = beats = 0
    for l in reversed(lines):
        if l["emotion"] not in DELIVERY: l["emotion"] = "neutral"
        if l["emotion"] == "slow":
            slow += 1
            if slow > 3: l["emotion"] = "neutral"
        if l["pause"] in ("beat", "long"):
            beats += 1
            if beats > 2: l["pause"] = "short"

def split_long(lines):
    out = []
    for l in lines:
        parts = re.split(r"(?<=[.?!])\s+", l["text"]) if len(l["text"].split()) > 18 else [l["text"]]
        chunks, buf = [], ""
        for p in parts:
            buf = (buf + " " + p).strip()
            if buf.count('"') % 2 == 0: chunks.append(buf); buf = ""
        if buf: chunks.append(buf)
        for i, c in enumerate(chunks):
            out.append({"text": c, "emotion": l["emotion"],
                        "pause": "short" if i < len(chunks) - 1 else l["pause"]})
    return out

def _tag(h):
    ascii_ = unicodedata.normalize("NFKD", str(h)).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]", "", ascii_).lower()

def build_ranked_models(m):
    ranked = []
    if m.GEMINI_API_KEY:
        ranked.append(("gemini", "gemini-3.5-flash-lite"))
        ranked.append(("gemini", "gemini-3.8-flash"))
        ranked.append(("gemini", "gemini-3.6-flash"))
    if m.GROQ_API_KEY:
        ranked.append(("groq", "llama-3.3-70b-versatile"))
        ranked.append(("groq", "qwen/qwen3-32b"))
        ranked.append(("groq", "openai/gpt-oss-120b"))
    if m.GEMINI_API_KEY:
        ranked.append(("gemini", "gemini-flash-latest"))
    env_gem = os.getenv("GEMINI_MODEL")
    env_groq = os.getenv("GROQ_MODEL")
    prefix = []
    if env_gem and m.GEMINI_API_KEY:
        prefix.append(("gemini", env_gem))
    if env_groq and m.GROQ_API_KEY:
        prefix.append(("groq", env_groq))
    ranked = prefix + ranked
    seen = set()
    out = []
    for pair in ranked:
        if pair not in seen:
            seen.add(pair)
            out.append(pair)
    return out

def make_get_script(m):
    def get_script(history):
        recent = [h.get("title", "") for h in history][-40:]
        ranked = build_ranked_models(m)
        if not ranked:
            raise RuntimeError("Add GEMINI_API_KEY or GROQ_API_KEY")
        m.log("Ranked LLM order: " + " -> ".join(f"{p}:{mo}" for p, mo in ranked))

        diagnostics = []
        def _write_diag():
            try:
                m.WORK.mkdir(exist_ok=True, parents=True)
                (m.WORK / "llm_diagnostics.json").write_text(json.dumps(diagnostics, indent=1))
            except Exception:
                pass

        dead = set()
        dna = sample_dna(history)
        feedback, draft, best, last = "", None, None, None
        story_rejections = 0

        for attempt in range(1, 8):
            alive = [(p, mo) for p, mo in ranked if (p, mo) not in dead]
            if not alive:
                _write_diag()
                raise RuntimeError(f"All LLM models failed in this session; last error: {last}")
            provider, model = alive[0]
            m.log(f"Story try {attempt}: {provider}/{model} | {dna['formula']} {dna['architecture']} {dna['hook']}")
            try:
                raw = m.extract_json(m.call_llm(provider, model, render_prompt(dna, history, feedback, draft)))
            except Exception as e:
                last = e
                dead.add((provider, model))
                diagnostics.append({"attempt": attempt, "provider": provider, "model": model, "error": str(e)[:300]})
                m.log(f"  call failed ({provider}/{model}): {str(e)[:200]}")
                continue

            try:
                script = m.validate_script(raw, recent)
                plan = raw.get("plan") or {}
                script["narrator_gender"] = dna["gender"]
                vq = m.clean_text(raw.get("viewer_question", ""))[:120]
                script["viewer_question"] = vq if vq.endswith("?") and not m.BLOCKLIST.search(vq) else ""
                script["plan"] = plan
                script["dna"] = dict(dna, event=plan.get("event", ""), anchor=plan.get("anchor_object", ""))
                d = m.channel_distinctiveness(script, history)
                if d["max_4g_overlap"] > 0.30: raise ValueError("reuses phrases from an earlier story")
                if d["opener_match"]: raise ValueError("line 1 opens like a recent story")
                if d["max_end_overlap"] > 0.70: raise ValueError("ending is too close to an earlier story")
                script["distinctiveness"] = d
                script["slop_score"], script["slop_categories"] = slop_report([l["text"] for l in script["script"]])
                script["hashtags"] = list(dict.fromkeys(t for t in map(_tag, raw.get("hashtags", [])) if t and not m.BLOCKLIST.search(t)))[:3]
                script["keywords"] = [k for k in script["keywords"] if not m.BLOCKLIST.search(k)]
                hard, soft = gate(raw, dna, ARCHITECTURES[dna["architecture"]], *dna["target_words"])
            except (ValueError, KeyError, TypeError, AttributeError) as e:
                last, feedback, draft = e, str(e)[:200], raw
                story_rejections += 1
                diagnostics.append({"attempt": attempt, "provider": provider, "model": model, "validation_error": str(e)[:300]})
                m.log(f"  rejected: {feedback}")
                if story_rejections >= 4:
                    dna, feedback, draft = sample_dna(history), "", None
                    story_rejections = 0
                time.sleep(2)
                continue

            for note in soft: m.log(f"  note: {note}")
            for note in hard: m.log(f"  gate: {note}")
            if hard and GATE_MODE == "enforce":
                if best is None or len(hard) < best[0]: best = (len(hard), script)
                feedback, draft = "; ".join(hard[:4]), raw
                story_rejections += 1
                diagnostics.append({"attempt": attempt, "provider": provider, "model": model, "gate_hard": hard[:4]})
                if story_rejections >= 4:
                    dna, feedback, draft = sample_dna(history), "", None
                    story_rejections = 0
                time.sleep(2)
                continue

            diagnostics.append({"attempt": attempt, "provider": provider, "model": model, "ok": True, "title": script["title"]})
            _write_diag()
            m.log_warnings(script)
            m.log(f"Story ok: {script['title']} | slop={script['slop_score']} | model={provider}/{model}")
            return script

        _write_diag()
        if best:
            m.log("Using best draft that passed safety checks")
            return best[1]
        raise RuntimeError(f"Could not get a valid story: {last}")
    return get_script

def install(m):
    m.build_prompt = build_prompt
    m.EMOTION_OFFSETS.update(DELIVERY)
    m.EMOTIONS.extend(e for e in DELIVERY if e not in m.EMOTIONS)
    m.MAX_RATE_STEP = 20
    m.PAUSES.update({"short": 0.22 * m.PAUSE_SCALE, "beat": 0.60 * m.PAUSE_SCALE})
    m.MALE_VOICES[:] = MALE
    m.FEMALE_VOICES[:] = FEMALE

    clean, polish, audio = m.clean_text, m.polish_delivery, m.build_audio
    m.clean_text = lambda t: clean(norm(t))
    def polish_delivery(lines):
        polish(lines); _cap_delivery(lines)
    async def build_audio(script, history):
        words, total = await audio(script, history)
        if total: m.log(f"Pace: {len(words) / total * 60:.0f} words per minute, {total:.1f}s")
        return words, total
    m.polish_delivery = polish_delivery
    m.enforce_pitch = split_long
    m.BAD_OPENERS = GREETING
    m.build_audio = build_audio
    m.get_script = make_get_script(m)
    m.log("story_engine v4 installed, gate mode: " + GATE_MODE)
