"""Deterministic checks. No network, no extra packages."""
import re, statistics

def norm(t):
    return (str(t).replace("\u2019","'").replace("\u2018","'")
            .replace("\u201c",'"').replace("\u201d",'"'))

def _rx(p): return re.compile(p, re.I)

SLOP = {
 "poetic":      (1,   _rx(r"\b(silence|echo(?:ed|es|ing)?|shadows?|whisper\w*|ache[sd]?|forever|ghosts? of|heartbeat|somewhere between)\b")),
 "simile":      (2,   _rx(r"\b(as if the \w+|like (?:a|an) (?:ghost|wave|knife|stone|weight|storm|fire|statue|stranger)|(?:felt|sounded) like (?:drowning|glass|thunder))\b")),
 "slogan":      (3,   _rx(r"\b(?:it|that|this)(?:'s| is| was)? ?(?:not|wasn't|isn't|n't)(?: just| only| about)? [^.?!,;]{1,40}[.,;] ?(?:it|that|this)(?:'s| is| was)\b|\b(?:it|that|this) (?:wasn't|isn't) [^.?!,;]{1,40}[.,;] ?(?:it|that|this) (?:was|is)\b")),
 "therapy":     (2,   _rx(r"\b(boundar(?:y|ies)|validat(?:e|ed|ion)|trauma\w*|healing|processing (?:it|my|this)|holding space|show(?:ed)? up for|my truth|toxic|closure)\b")),
 "profound":    (3,   _rx(r"\b(and that's (?:the thing|when)|maybe that's what|that's what (?:love|family|friendship) (?:is|does)|funny how|some things (?:never|don't))\b")),
 "lesson":      (3,   _rx(r"\b(i(?:'ve)? learned|i reali[sz]ed|the truth is|that's when i knew|sometimes the|taught me|the lesson)\b")),
 "emotion_tell":(1,   _rx(r"\b(i felt (?:so )?\w+|a wave of|overwhelmed|my heart (?:sank|dropped|broke)|filled with|couldn't stop thinking)\b")),
 "hedge":       (0.5, _rx(r"\b(somehow|in a way|for some reason|almost as though|i guess you could say)\b")),
 "vague":       (1,   _rx(r"\b(something (?:changed|shifted|felt off)|everything changed|things were different|in that moment)\b")),
 "overwrought":(2,    _rx(r"\b(shattered|crumbled|unravel\w*|the weight of|deafening|palpable|suffocating|testament)\b")),
 "stiff":       (0.5, _rx(r"\b(did not|do not|does not|was not|were not|could not|would not|cannot|i am|it is|that is|i have been)\b")),
 "polite_talk": (2,   _rx(r"\b(i appreciate|i understand (?:that|how)|thank you for|i just wanted to say|what i mean is|let me explain|i want you to know|you mean a lot|i hear you|no worries at all)\b")),
 "cta":         (3,   _rx(r"\b(subscribe|follow for|like and|comment below|let me know in|part two|part 2)\b")),
}

def slop_report(lines):
    report, score = {}, 0.0
    for i, t in enumerate(map(norm, lines), 1):
        for name, (w, rx) in SLOP.items():
            if rx.search(t):
                report.setdefault(name, []).append(i)
                score += w
    return round(score, 1), report

_WORD = re.compile(r"[a-z0-9']+")
STOP = set("the a an and or but of to in on at for with my his her their our your i he she they we it is was be been had has have that this not so just said goes like".split())
def content(t): return {w for w in _WORD.findall(norm(t).lower()) if w not in STOP and len(w) > 2}

PEOPLE = _rx(r"\b(mom|dad|mum|sister|brother|aunt|uncle|cousin|grandma|grandpa|friend|boss|manager|coworker|roommate|neighbou?r|landlord|teacher|family|i|my)\b")
TENSION = _rx(r"\b(never|not|isn't|wasn't|can't|don't|wrong|faking|lost|almost|secret|sent|found|reading|caught|allowed|anymore|meant for|asked|lie|stole|still|again|yet)\b")
NUMBER = _rx(r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten|twenty|thirty|forty|fifty|sixty[- ]?\w*|hundred|monday|tuesday|wednesday|thursday|friday|saturday|sunday|january|march|june|july|august|september|october|november|december|a\.m\.|p\.m\.)\b")
ABSTRACT = _rx(r"\b(something|things?|everything|feelings?|life|love|moment|truth|memories|change[sd]?)\b")
GREETING = _rx(r"^[\"' ]*(hey|hi|hello|welcome|so|okay|ok|alright|have you ever|let me tell you|this is a story|story time)\b")

def hook_score(hook, last_line=""):
    h = norm(hook).strip()
    if GREETING.match(h): return 0, ["greeting or throat-clearing"]
    n, score, why = len(h.split()), 30, []
    if n <= 10: score += 20
    elif n <= 12: score += 10
    else: score -= 15; why.append("over 12 words")
    if PEOPLE.search(h): score += 15
    else: why.append("no person")
    if TENSION.search(h): score += 20
    else: why.append("nothing is wrong yet")
    if NUMBER.search(h): score += 10
    if h.startswith('"'): score += 5
    if ABSTRACT.search(h): score -= 30; why.append("vague noun")
    if h.count(",") >= 2: score -= 10; why.append("too many clauses for the ear")
    if h.endswith(("...", "\u2026")): score -= 15; why.append("trails off")
    if len(content(h) & content(last_line)) >= 3: score -= 20; why.append("gives away the ending")
    return max(0, min(100, score)), why

QUOTE = re.compile(r'"[^"]+"')
TAG = _rx(r"\b(said|says|goes|went|was like|i'm like|[a-z]+'s like|is like|asked|told me|texted)\b")

def dialogue_stats(lines):
    ls = [norm(t) for t in lines]
    spoken = [t for t in ls if QUOTE.search(t) or TAG.search(t)]
    words = sum(len(t.split()) for t in ls) or 1
    quoted = sum(len(q.split()) for t in ls for q in QUOTE.findall(t))
    q = [len(x.split()) for t in ls for x in QUOTE.findall(t)]
    qcv = round(statistics.pstdev(q) / statistics.mean(q), 2) if len(q) >= 3 else None
    return dict(turns=len(spoken), share=round(quoted / words, 2), qcv=qcv,
                untagged=[i for i, t in enumerate(ls, 1) if QUOTE.search(t) and not TAG.search(t)
                          and not (i > 1 and TAG.search(ls[i-2]))])

def rhythm(lines):
    s = [p for p in re.split(r"(?<=[.?!])\s+", " ".join(map(norm, lines))) if p.strip()]
    n = [len(x.split()) for x in s] or [0]
    mean = statistics.mean(n)
    return dict(sentences=len(n), mean=round(mean, 1),
                cv=round(statistics.pstdev(n) / mean, 2) if mean else 0,
                tiny=sum(x <= 4 for x in n))

def check_beats(raw_lines, beats):
    want = [b[0] for b in beats]
    got = []
    for l in raw_lines:
        b = str(l.get("beat", ""))
        if not got or got[-1][0] != b: got.append([b, 0])
        got[-1][1] += len(str(l.get("text", "")).split())
    if [b for b, _ in got] != want:
        return [f"beats must appear once each in this order: {', '.join(want)}"]
    total = sum(w for _, w in got) or 1
    return [f"beat '{k}' has {w} words, aim for about {round(total*p/100)}"
            for (k, p, _), (_, w) in zip(beats, got) if abs(100*w/total - p) > max(8, p*0.6)]

def check_plan(plan, lines):
    out, n = [], len(lines)
    anchor = content(plan.get("anchor_object", ""))
    if anchor:
        hits = [i for i, t in enumerate(lines) if anchor & content(t)]
        if not hits or hits[0] > n * 0.4 or hits[-1] < n * 0.6:
            out.append("anchor_object must appear early in passing and come back near the end")
    held = content(plan.get("held_back", "")) - content(plan.get("event", "")) - anchor
    early = content(" ".join(lines[: n // 2]))
    if len(held) >= 3 and len(held & early) / len(held) > 0.6:
        out.append("held_back is given away in the first half")
    return out

PLAN_KEYS = ("event", "want", "obstacle", "wrong_belief", "question", "anchor_object", "held_back", "what_it_changes", "last_line")

def check_plan_fields(plan):
    out = [f"plan.{k} is empty" for k in PLAN_KEYS if not str(plan.get(k, "")).strip()]
    if len(str(plan.get("anchor_object", "")).split()) > 3: out.append("anchor_object must be one or two words")
    if len(str(plan.get("event", "")).split()) > 30: out.append("event must be one flat sentence")
    held, wrong = content(plan.get("held_back", "")), content(plan.get("wrong_belief", ""))
    if held and wrong and len(held & wrong) / len(held) > 0.6: out.append("held_back and wrong_belief say the same thing")
    return out

def check_delivery(raw_lines):
    emo = [l.get("emotion") for l in raw_lines]
    pau = [l.get("pause") for l in raw_lines]
    out = []
    if emo.count("slow") > 3: out.append("more than 3 slow lines")
    if pau.count("beat") > 2: out.append("more than 2 beat pauses")
    if "slow" in emo and emo.index("slow") < len(emo) * 0.3: out.append("slow line too early")
    return out

SPEAKER = _rx(r"\b(i|he|she|they|mom|dad|mum|aunt|uncle|boss|manager|[a-z]+) (?:goes|said|asked|says|was like|is like|texted)\b|\bi'm like\b")

def family_check(family, lines, plan):
    n, out = len(lines), []
    anchor = content(plan.get("anchor_object", ""))
    hits = [i for i, t in enumerate(lines) if anchor & content(t)] if anchor else []
    if family == "slip" and not any(QUOTE.search(t) or TAG.search(t) for t in lines[n // 2:]):
        out.append("slip: nobody answers it in the second half")
    if family == "unsaid":
        who = {m.group(1).lower() if m.group(1) else "i" for t in lines for m in SPEAKER.finditer(norm(t))}
        if len(who) < 2: out.append("unsaid: fewer than two speakers")
    if family == "snowball" and len(hits) < 3:
        out.append("snowball: the anchor comes up fewer than 3 times, so nothing grows")
    if family in ("gap", "kind") and hits and hits[0] > 3:
        out.append(f"{family}: anchor first appears on line {hits[0] + 1}, plant it by line 4")
    return out

HOOK_MARKERS = {
    "exact_time":  lambda h: bool(NUMBER.search(h)),
    "never_did":   lambda h: bool(re.search(r"\bnever\b", h, re.I)),
    "quote_drop":  lambda h: h.lstrip().startswith('"'),
    "bad_count":   lambda h: len(NUMBER.findall(h)) >= 2 or len(re.findall(r"\$\d|\b\w+ dollars\b", h, re.I)) >= 1,
    "would_you":   lambda h: h.rstrip().endswith("?"),
    "just_sent":   lambda h: bool(re.search(r"\bjust sent\b", h, re.I)),
    "still_thinks":lambda h: bool(re.search(r"\bstill thinks\b", h, re.I)),
    "banned":      lambda h: bool(re.search(r"\b(not allowed|banned|can't (?:go|come|touch))\b", h, re.I)),
    "family_rule": lambda h: bool(re.search(r"\b(don't|never|not)\b", h, re.I)),
    "my_name_on":  lambda h: bool(re.search(r"\bmy name\b", h, re.I)),
    "heard_name":  lambda h: bool(re.search(r"\bheard\b", h, re.I)),
    "confession":  lambda h: bool(re.search(r"\b(i've been|i have been|i never told)\b", h, re.I)),
}

def hook_marker(hook_id, text):
    f = HOOK_MARKERS.get(hook_id)
    return [] if f is None or f(norm(text)) else [f"line 1 does not look like the '{hook_id}' pattern"]

def gate(raw, dna, arch, lo, hi):
    raw_lines = raw.get("script") or []
    lines = [norm(l.get("text", "")) for l in raw_lines]
    if not lines: return ["no script"], []
    plan, hard, soft = raw.get("plan") or {}, [], []
    words = sum(len(t.split()) for t in lines)
    if not lo * 0.9 <= words <= hi * 1.1: hard.append(f"{words} words, need {lo} to {hi}")
    hs, why = hook_score(lines[0], lines[-1])
    if hs < 60: hard.append(f"line 1 is weak ({', '.join(why)})")
    score, report = slop_report(lines)
    if score >= 4: hard.append("written-sounding phrases: " + ", ".join(f"{k} on line {v}" for k, v in report.items()))
    hard += check_plan_fields(plan)
    hard += check_plan(plan, lines)
    d = dialogue_stats(lines)
    if d["turns"] < arch["turns"][0]: hard.append(f"need at least {arch['turns'][0]} spoken lines with who said it")
    mine = len(re.findall(r"\b(i|i'm|i've|i'd|i'll|me|my)\b", " ".join(lines), re.I))
    if mine < 3: hard.append("narrator must speak as I")
    soft += check_beats(raw_lines, arch["beats"]) + check_delivery(raw_lines)
    soft += family_check(dna.get("family", ""), lines, plan)
    soft += hook_marker(dna.get("hook", ""), lines[0])
    if d["qcv"] is not None and d["qcv"] < 0.3: soft.append(f"spoken lines are all the same length (cv {d['qcv']})")
    if d["untagged"]: soft.append(f"quote with no speaker tag on lines {d['untagged']}")
    r = rhythm(lines)
    if r["cv"] < 0.4 or r["tiny"] < 2: soft.append(f"even rhythm (cv {r['cv']}, short sentences {r['tiny']})")
    if any(len(t.split()) > 18 for t in lines): soft.append("line over 18 words")
    return hard, soft
