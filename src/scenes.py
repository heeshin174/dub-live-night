import re

LINE_MAX_MS = 8000
LINE_GAP_MS = 700
SCENE_MAX_MS = 120_000
SCENE_MIN_MS = 20_000
WORD_MAX_MS = 900
TOGETHER_MS = 500

CJK = "\u3040-\u30ff\u3400-\u9fff"
UNSPACED = re.compile(rf"[{CJK}]")
CLOSING = "、。！？，」』）…"
TOKEN = re.compile(rf"\s*(?:[{CJK}]|[^\s{CJK}{CLOSING}]+|[{CLOSING}])[{CLOSING}]*")
NOISE = re.compile(r"\[[^\]]*\]|（[^）]*）|\([^)]*\)|[♪♫]|>>")
UNTITLED = re.compile(r"<Untitled Chapter \d+>")
SENTENCE_END = re.compile(r"[.!?。！？…][\"'”’」』)]*$")
CLAUSE_END = re.compile(r"[,;:、，—]$")


def parse_words(track):
    spoken = [e for e in track.get("events", []) if "".join(s.get("utf8", "") for s in e.get("segs", [])).strip()]
    events = join_simultaneous(spoken)
    words = []
    for index, event in enumerate(events):
        start = event["tStartMs"]
        end = start + event.get("dDurationMs", 0)
        if index + 1 < len(events):
            end = min(end, max(start, events[index + 1]["tStartMs"]))
        segs = [{**event["segs"][0], "utf8": " " + event["segs"][0].get("utf8", "")}, *event["segs"][1:]]
        if len(segs) > 1:
            starts = [start + s.get("tOffsetMs", 0) for s in segs]
            pieces = [(s.get("utf8", ""), a, min(b, a + WORD_MAX_MS)) for s, a, b in zip(segs, starts, starts[1:] + [end])]
        else:
            pieces = [(segs[0]["utf8"], start, end)]
        for text, a, b in pieces:
            words += spread(NOISE.sub(" ", text), a, max(a, b))
    return words


def join_simultaneous(events):
    joined = []
    for event in events:
        last = joined[-1] if joined else None
        whole = last and len(last["segs"]) == len(event["segs"]) == 1
        if whole and event["tStartMs"] - last["tStartMs"] < TOGETHER_MS:
            end = max(e["tStartMs"] + e.get("dDurationMs", 0) for e in (last, event))
            text = last["segs"][0]["utf8"] + "\n" + event["segs"][0]["utf8"]
            joined[-1] = {"tStartMs": last["tStartMs"], "dDurationMs": end - last["tStartMs"], "segs": [{"utf8": text}]}
        else:
            joined.append(event)
    return joined


def spread(text, start, end):
    tokens = [t.strip() if not t[0].isspace() or UNSPACED.match(t.strip()) else " " + t.strip() for t in TOKEN.findall(text)]
    total = sum(len(t) for t in tokens)
    words, done = [], 0
    for token in tokens:
        a = start + (end - start) * done // total
        done += len(token)
        words.append({"text": token, "start": a, "end": start + (end - start) * done // total})
    return words


def build_lines(words):
    groups, current = [], []
    for word in words:
        if current and (word["start"] - current[-1]["end"] > LINE_GAP_MS or SENTENCE_END.search(current[-1]["text"])):
            groups.append(current)
            current = []
        current.append(word)
    if current:
        groups.append(current)
    return [to_line(part) for group in groups for part in split_long(group)]


def split_long(words):
    if len(words) < 2 or words[-1]["end"] - words[0]["start"] <= LINE_MAX_MS:
        return [words]
    middle = (words[0]["start"] + words[-1]["end"]) / 2
    half = (words[-1]["end"] - words[0]["start"]) / 2

    def score(i):
        pause = words[i]["start"] - words[i - 1]["end"]
        clause = 2000 if CLAUSE_END.search(words[i - 1]["text"]) else 0
        inside_word = 1000 if UNSPACED.match(words[i]["text"]) else 0
        return pause + clause - inside_word - 1500 * abs(words[i]["start"] - middle) / half

    cut = max(range(1, len(words)), key=score)
    return split_long(words[:cut]) + split_long(words[cut:])


def to_line(words):
    return {
        "start": words[0]["start"],
        "end": words[-1]["end"],
        "text": "".join(w["text"] for w in words).strip(),
        "words": words,
    }


def build_scenes(lines, chapters):
    groups = []
    for title, chapter_lines in by_chapter(lines, chapters):
        groups += [(title, part) for part in split_scene(chapter_lines)]
    merged = []
    for title, part in groups:
        if merged and span(part) < SCENE_MIN_MS and span(merged[-1][1] + part) <= SCENE_MAX_MS:
            merged[-1] = (merged[-1][0], merged[-1][1] + part)
        else:
            merged.append((title, part))
    return [{"title": title, "lines": part} for title, part in merged]


def by_chapter(lines, chapters):
    if not chapters:
        return [("", lines)]
    ends = [c["start_time"] * 1000 for c in chapters[1:]] + [float("inf")]
    starts = [float("-inf")] + ends[:-1]
    groups = [
        ("" if UNTITLED.fullmatch(c["title"]) else c["title"], [l for l in lines if start <= l["start"] < end])
        for c, start, end in zip(chapters, starts, ends)
    ]
    return [(title, part) for title, part in groups if part]


def split_scene(lines):
    if span(lines) <= SCENE_MAX_MS:
        return [lines]
    parts = -(-span(lines) // SCENE_MAX_MS)
    target = lines[0]["start"] + span(lines) / parts
    reach = SCENE_MAX_MS / 4

    def score(i):
        return lines[i]["start"] - lines[i - 1]["end"] - 2000 * abs(lines[i]["start"] - target) / reach

    cut = max(range(1, len(lines)), key=score)
    return split_scene(lines[:cut]) + split_scene(lines[cut:])


def span(lines):
    return lines[-1]["end"] - lines[0]["start"]
