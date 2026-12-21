"""Put the `category` research to a model, and score whatever answers against the categories already researched.

For the `category` cells that rest on a seed (2,758 on 2026-09-20). Its measurement is the reason those
cells are filled by a reading rather than a batch, and the next candidate model is scored the same way,
by this module, so the scores stay comparable.

A **question** is one (country, term) group of level-1 units: Turkey's 81 provinces are one. Its
evidence is already on disk - every dataset's word, the ISO register's category and Wikidata's
`P31` sit in each unit's own `category` reason, and English Wikipedia's titles and list
articles sit in the mirror (:mod:`src.mirror`). Two sets come out, in one shape:

    gate       groups whose category was researched - the answer is held back, and a candidate is scored on it
    questions  groups whose cells say NOT RESEARCHED - the live job

**Neither prompt carries the term the card has today.** For a gate question it is the answer, and
for a live one it is the dataset's word, which is in the evidence anyway; showing it anchors.

**What the gate found, 2026-09-20**: the best cheap model agreed on 81% of questions, four models
unanimous on 88.4% - correlated error, not independent evidence - and on the live set they confirmed
the cell's own word 172 times of 183. Tools over the mirror helped; what separated models after that
was calibration, and only a frontier model marked the contested cases or asked for the web. It also
showed the researched Peru verdict wrong (overturned 2026-09-21 by Jens Nordmark (@nordmarj): a
tie-breaker is a reason to re-read a verdict first).

**A quote must be supplied text.** Every quote in an answer is checked against every character the
model was shown - the prompt, each tool result, each web result - and one that is not there is
listed in `unsupplied_quotes`. An invented citation is the failure mode that matters, and it is
cheap to catch. The API key is read from `openrouter.key` at call time and never printed.

    uv run python -m src.categoryread --bundle
    uv run python -m src.categoryread --ask gate --model z-ai/glm-5.3-flash [--tools] [--jobs 8]
    uv run python -m src.categoryread --score
    uv run python -m src.categoryread --triage
"""

from __future__ import annotations

import collections
import concurrent.futures as cf
import csv
import itertools
import json
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from src import attribution, mirror, notedata
from . import datasets

NOTES = datasets.resolve("assets/notes/regions.tsv")
OUT = Path("reports/categoryread")
KEYFILE = Path("openrouter.key")
URL = "https://openrouter.ai/api/v1/chat/completions"
HEAD = "What each source says: "
# The sentence that ended the clause in cells written before `#why` became content-only (2026-11-17); an older
# cell may still carry it. Without it the clause ends where its own sentence does (:func:`_clause`).
TAIL = ". Recheck in reports/connections.json"
# How each source's part of the clause opens: a `; ` before anything else ends the clause.
_SOURCE_LABELS = ("GADM", "Natural Earth", "Overture", "geoBoundaries", "COD-AB", "ISO 3166-2", "Wikidata")
NOT_RESEARCHED = "NOT RESEARCHED"
MAX_ROUNDS = 7
BUCKETS = ((1, 1, "1 unit"), (2, 4, "2-4"), (5, 14, "5-14"), (15, 10**6, "15+"))

# `GADM 4.1 `Province` on AFG.10_1, the dataset this card is drawn from`
_DATASET = re.compile(r"(GADM 4\.1|Natural Earth|Overture|geoBoundaries|COD-AB) `([^`]*)` on (\S+?)[,)\s]")
_REGISTER = re.compile(r"ISO 3166-2 register `([^`]*)`")
_P31 = re.compile(r"Wikidata P31 ((?:`[^`]*`(?:, )?)+)")
_QUOTED = re.compile(r"`([^`]*)`")
_SHORT = {"GADM 4.1": "gadm", "Natural Earth": "ne", "Overture": "ovt",
          "geoBoundaries": "gb", "COD-AB": "cod"}


# ---------------------------------------------------------------------------- the questions

def sources_said(reason: str) -> dict[str, list[str]]:
    """What each source says, read back out of a unit's `category` reason (its "What each source says" clause)."""
    if HEAD not in reason:
        return {}
    clause = _clause(reason.split(HEAD, 1)[1])
    said: dict[str, list[str]] = collections.defaultdict(list)
    for dataset, word, _unit in _DATASET.findall(clause + " "):
        said[_SHORT[dataset]].append(word)
    said["register"] += _REGISTER.findall(clause)
    for blob in _P31.findall(clause):
        said["wikidata_p31"] += _QUOTED.findall(blob)
    return dict(said)


def _clause(rest: str) -> str:
    """The clause after "What each source says: ", up to the end of its own sentence: the old closing sentence,
    else the first `. ` outside a backtick quote, or a `; ` not followed by another source's label."""
    if TAIL in rest:
        return rest.split(TAIL, 1)[0]
    quoted = False
    for i, ch in enumerate(rest):
        if ch == "`":
            quoted = not quoted
        elif quoted:
            continue
        elif ch == "." and (i + 1 == len(rest) or rest[i + 1] == " "):
            return rest[:i]
        elif ch == ";" and rest[i + 1:i + 2] == " " and not rest[i + 2:].startswith(_SOURCE_LABELS):
            return rest[:i]
    return rest


def bundle(notes: Path = NOTES, root: Path = mirror.MIRROR) -> tuple[list[dict], list[dict]]:
    """(gate, questions): one record per (country, term) group of level-1 units."""
    pages, by_country = mirror.catalogue(Path(root))
    titles = {r["scope"]: r["title"] for r in pages.values()
              if r["wiki"] == "en" and r["kind"] == "region"}

    header, rows = notedata.read_table(notes)
    at = {n: i for i, n in enumerate(header)}
    groups: dict[tuple[str, str], dict] = {}
    for row in (r + [""] * (len(header) - len(r)) for r in rows if r):
        code, term = row[0], row[at["category"]].strip()
        if not term or ("." not in code and "-" not in code):   # level 0 has its own rule: the polity type
            continue
        reason = attribution.parse(row[at["#why"]], notedata.ATTRIBUTABLE).get("category", "")
        said = sources_said(reason)
        if not said:
            continue
        g = groups.setdefault((notedata.country_of(code), term), {
            "researched": True, "codes": [], "samples": [],
            "said": collections.defaultdict(collections.Counter)})
        # Known only if EVERY unit was researched: a group with any seeded unit is live work, and
        # no fair test of a model. On 2026-09-21 this put 20 researched units in the live set,
        # sharing groups with seeded ones. Deciding from the group's first unit alone would hang
        # on the order of the rows.
        g["researched"] = g["researched"] and NOT_RESEARCHED not in reason
        g["codes"].append(code)
        for source, words in said.items():
            g["said"][source].update(words)
        if len(g["samples"]) < 8:
            g["samples"].append({"code": code, "name": row[at["placeEng"]].strip(),
                                 "english_wikipedia_title": titles.get(code, "")})

    gate, live = [], []
    for (iso3, term), g in sorted(groups.items()):
        lists = []
        for key in by_country.get(iso3, []):
            rec = pages[key]
            if rec["wiki"] == "en" and rec["kind"] == "subdivision-list" and len(lists) < 4:
                lists.append({"title": rec["title"],
                              "lead": mirror.article_lead(rec["pageid"], root=root)})
        q = {"id": f"{iso3}::{term.replace(' ', '_')}", "country_iso3": iso3,
             "units": len(g["codes"]),
             "what_each_dataset_calls_them": {k: dict(v) for k, v in g["said"].items()},
             "sample_units": g["samples"],
             "english_wikipedia_subdivision_articles": lists}
        if g["researched"]:
            gate.append(dict(q, KNOWN_ANSWER=term))
        else:
            live.append(q)
    return gate, live


# Never shown to a reader: the answer, and the id, which is `<ISO3>::<term>` - the decided term on a
# gate question and the cell's current word on a live one. A reading this module recorded before
# 2026-09-30 was shown the id, and so the term it was asked for: it is no fair score.
HIDDEN = ("KNOWN_ANSWER", "id")


def shown(q: dict) -> dict:
    """The question as a reader sees it: everything but :data:`HIDDEN`."""
    return {k: v for k, v in q.items() if k not in HIDDEN}


def prompt(q: dict) -> str:
    shown_q = shown(q)
    return ("Adjudicate the English term for these first-level units.\n\n"
            + json.dumps(shown_q, ensure_ascii=False, indent=1))


def _flat(text: str) -> str:
    return " ".join(str(text).split())


def unsupplied(quotes, supplied: list[str]) -> list[str]:
    """Every quote that is not, whitespace aside, a substring of what the model was shown.

    `supplied` must be what was *sent* - the prompt as rendered, each tool result as serialised -
    because two renderings of one record differ around its braces: indented, `"gadm": { "State":
    9 }`; compact, `"gadm": {"State": 9}`. It is strict by design. On 2026-09-20 the rejections
    were models writing `State: 9` for `"State": 9` - not verbatim, and flagged correctly; moving
    the check from compact to indented JSON left every model's count where it was."""
    have = _flat(" ".join(supplied))
    return [str(s) for s in (quotes or []) if _flat(s) not in have]


# ---------------------------------------------------------------------------- asking a model

RULES = """\
Rules this project has already settled, which you must apply:

1. The answer is the ESTABLISHED English term for this kind of unit - the word English \
encyclopaedias and the country's own English-language publications use. Not a literal translation \
someone invented, and not a dictionary gloss nobody writes. Where English has borrowed the local \
word (oblast, voivodeship, governorate, canton), the borrowed word wins if English sources use it.
2. A GOVERNING BODY IS NOT A UNIT TYPE. A category answering "what body sits there" (island \
council, regional council, unitary authority) answers the wrong question. Answer with the kind of \
PLACE. The exception is where English names the unit by its council - Malta's "local council", \
Trinidad's "regional corporation" - because the sources use that phrase for the locality itself.
3. BEWARE A TERM THAT NAMES A DIFFERENT TIER. Azerbaijan's units were called "municipality" \
because a source described a separate, LOWER tier of ~1,607 elected bodies; the right answer was \
a type of city. Check the term against the UNIT COUNT and the sample names.
4. WATCH FOR RENAMES, IN BOTH DIRECTIONS. A dataset or an article title can lag a reform by years, \
and an article can describe a reform the country's own usage has not followed. Say which it is.
5. Answer as a LOWERCASE SINGULAR NOUN PHRASE: "province", "oblast", "local council".
6. COUNT THE SOURCES BEHIND EACH CANDIDATE. The boundary datasets, the ISO register, Wikidata P31, \
the units' article TITLES and the prose of the articles you read are separate sources. If two or \
more support your runner-up, you do NOT have a high-confidence answer: produce a quote that \
explains the runner-up away (a reform date, an explicit "formerly", a statement that one word is \
informal) or escalate. A split between titles and datasets is a conflict, not a majority.
7. THE SPECIFIC TERM, NOT THE GENERIC ONE (ruled 2026-09-18, written here 2026-09-30). The answer is \
the most specific type English uses for these units - their statutory or status-bearing phrase, \
often the country's ordinary type word with a qualifying word before it, or a local type word \
English uses for these units alone - not the head noun they share with their country's other \
units. A register or Wikidata value that flattens a country's types into one broad class does not \
override it, and rule 6's count does not either: four sources saying the generic word is the \
generic word said often. What decides is whether English uses the specific phrase for these units \
(their article, the list article, the law's official English); quote that. But a category is a \
TYPE, never the unit's own name: where the specific-looking phrase is simply what one unit is \
called (its proper name, capitalised, with no sibling of the same kind), answer the type word inside \
it. (No example is given here on purpose: examples would be answers.)"""

FLAGS = """\
SAY SO WHEN YOU ARE NOT SURE. A confident wrong answer is the worst outcome; a flagged one costs a \
person two minutes.
- "need_web": true with a "web_query" when the local mirror CANNOT settle it (silent, \
contradictory, or evidently lagging a reform). You will be asked again with a web search.
- "escalate": true with an "open_question" when it needs a HUMAN RULING - the sources genuinely \
conflict, or two English terms are both defensible. Name the alternatives and the evidence."""

ANSWER = """\
Reply with ONLY a JSON object:
{"term": "...", "confidence": "high"|"medium"|"low", "quotes": ["..."], "cites": ["wiki:en:1@2"], \
"runner_up": "...", "why_runner_up_lost": "...", "reasoning": "...", "tier_doubt": false, \
"rename_note": "", "need_web": false, "web_query": "", "escalate": false, "open_question": ""}
"quotes": 1-4 strings copied EXACTLY from the evidence or an article you read. "cites": the `cite` \
strings read_article returned. Invent nothing."""

SYSTEM_PLAIN = ("You decide what ENGLISH calls a country's first-level administrative units, for a "
                "geography flashcard deck. Adjudicate over the evidence given; do not rely on memory "
                "for facts it does not support.\n\n" + RULES + "\n\n" + ANSWER)
SYSTEM_TOOLS = ("You decide what ENGLISH calls a country's first-level administrative units, for a "
                "geography flashcard deck. You have tools onto an offline Wikipedia mirror pinned to "
                "fixed revisions. USE THEM rather than memory: read the country's subdivision-list "
                "article and at least one unit's own article, and test each candidate against "
                "them.\n\n" + RULES + "\n\n" + FLAGS + "\n\nWhen you have read enough, reply with "
                "no tool call. " + ANSWER)
WEB_NUDGE = ("A web search is now in this message's context; your local reading was inconclusive: "
             "{why}\nSettle it with the web results under the same rules, and answer now with ONLY "
             "the JSON object, quoting the web text you relied on and listing its URLs in \"urls\". "
             "If the web cannot settle it either, answer with confidence \"low\" and escalate.")


def _post(payload: dict, tries: int = 4) -> dict:
    body = json.dumps(payload).encode()
    for attempt in range(tries):
        req = urllib.request.Request(URL, data=body, headers={
            "Authorization": f"Bearer {KEYFILE.read_text(encoding='utf-8').strip()}",
            "Content-Type": "application/json", "X-Title": "World in Flashcards Map Renderer category read"})
        try:
            with urllib.request.urlopen(req, timeout=240) as r:
                return json.load(r)
        except (urllib.error.URLError, OSError, ValueError):
            if attempt == tries - 1:
                raise
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("unreachable")


def _json_in(text: str) -> dict:
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        return json.loads(m.group(0)) if m else {}
    except ValueError:
        return {}


def ask(model: str, q: dict, tools: bool = False, root: Path = mirror.MIRROR) -> dict:
    """One question, one model. With `tools`, the model reads the mirror, and may ask once for a
    web search when the mirror cannot settle it; either way every quote is checked against
    everything it was shown."""
    messages = [{"role": "system", "content": SYSTEM_TOOLS if tools else SYSTEM_PLAIN},
                {"role": "user", "content": prompt(q)}]
    supplied, reads, cost, usage = [prompt(q)], [], 0.0, [0, 0]

    def spend(got: dict) -> None:
        nonlocal cost
        u = got.get("usage") or {}
        usage[0] += u.get("prompt_tokens") or 0
        usage[1] += u.get("completion_tokens") or 0
        cost += u.get("cost") or 0

    rounds, text = 0, ""
    try:
        for rounds in range(1, (MAX_ROUNDS if tools else 1) + 1):
            payload = {"model": model, "temperature": 0, "messages": messages}
            last = not tools or rounds == MAX_ROUNDS
            if tools and not last:
                payload["tools"] = mirror.TOOLS
            else:
                payload["response_format"] = {"type": "json_object"}
                if tools:
                    messages.append({"role": "user", "content": "Answer now; no more tool calls."})
            got = _post(payload)
            spend(got)
            msg = got["choices"][0]["message"]
            calls = msg.get("tool_calls") or []
            messages.append({"role": "assistant", "content": msg.get("content"),
                             **({"tool_calls": calls} if calls else {})})
            if not calls:
                text = msg.get("content") or ""
                break
            for tc in calls:
                fn = tc.get("function") or {}
                args = _json_in(fn.get("arguments") or "{}")
                result = mirror.serve(fn.get("name", ""), args, root=root)
                blob = json.dumps(result, ensure_ascii=False)
                supplied.append(blob)
                if fn.get("name") == "read_article":
                    reads.append({"args": args, "cite": result.get("cite", ""),
                                  "error": result.get("error", "")})
                messages.append({"role": "tool", "tool_call_id": tc.get("id"),
                                 "content": blob[:14000]})
        out = _json_in(text)

        web_urls: list[str] = []
        if tools and out.get("need_web") and out.get("web_query"):
            got = _post({
                "model": model, "temperature": 0, "response_format": {"type": "json_object"},
                "plugins": [{"id": "web", "max_results": 6,
                             "search_prompt": str(out["web_query"])[:300]}],
                "messages": messages + [{"role": "user", "content": WEB_NUDGE.format(
                    why=_flat(out.get("reasoning") or out.get("open_question") or "")[:400])}]})
            spend(got)
            msg = got["choices"][0]["message"]
            for ann in msg.get("annotations") or []:
                cit = (ann or {}).get("url_citation") or {}
                if cit.get("url"):
                    web_urls.append(cit["url"])
                    supplied.append(f"{cit.get('title', '')} {cit.get('content', '')} {cit['url']}")
            after = _json_in(msg.get("content") or "")
            web_urls += [u for u in after.get("urls") or [] if u not in web_urls]
            out = {**out, **after, "need_web": True}
    except Exception as exc:                   # noqa: BLE001 - recorded on the answer, not raised
        return {"id": q["id"], "model": model, "tools": tools, "rounds": rounds,
                "error": f"{type(exc).__name__}: {exc}"[:300]}

    served = {r["cite"] for r in reads if r["cite"]}
    have = _flat(" ".join(supplied))
    return {
        "id": q["id"], "model": model, "tools": tools, "rounds": rounds,
        "term": str(out.get("term", "")).strip().lower(),
        "confidence": out.get("confidence", ""), "quotes": out.get("quotes", []),
        "cites": out.get("cites", []),
        "runner_up": out.get("runner_up", ""), "why_runner_up_lost": out.get("why_runner_up_lost", ""),
        "reasoning": out.get("reasoning", ""), "rename_note": out.get("rename_note", ""),
        "tier_doubt": bool(out.get("tier_doubt")),
        "escalate": bool(out.get("escalate")), "open_question": out.get("open_question", ""),
        "used_web": bool(web_urls) or bool(out.get("need_web")), "web_urls": web_urls,
        "unsupplied_quotes": unsupplied(out.get("quotes"), supplied),
        "unsupplied_urls": [u for u in re.findall(r"https?://\S+", json.dumps(out, ensure_ascii=False))
                            if u.rstrip('",.') not in have],
        "cites_not_served": [c for c in out.get("cites") or [] if c not in served],
        "reads": reads, "tokens": usage, "cost": cost,
    }


def answers_path(which: str, model: str, tools: bool, out: Path = OUT) -> Path:
    return out / "answers" / f"{which}--{model.replace('/', '_')}{'--tools' if tools else ''}.jsonl"


def load_answers(path: Path, answered_only: bool = False) -> dict[str, dict]:
    """The last answer per question that did not fail outright. A resumed run appends, so a file
    holds duplicates, and counting lines rather than questions inflates every figure.

    An answer with an empty term is still the model's answer, and scoring counts it as a miss -
    dropping it flatters the model. `answered_only` drops it, which is right for one purpose
    only: deciding what a resumed run should ask again."""
    got: dict[str, dict] = {}
    if path.exists():
        for line in path.open(encoding="utf-8"):
            rec = json.loads(line)
            if not rec.get("error") and (rec.get("term") or not answered_only):
                got[rec["id"]] = rec
    return got


def run(which: str, model: str, tools: bool = False, jobs: int = 8, out: Path = OUT) -> Path:
    """Ask every question of a set, resuming: a cached answer is never paid for twice."""
    qs = [json.loads(l) for l in (out / f"{which}.jsonl").open(encoding="utf-8")]
    path = answers_path(which, model, tools, out)
    path.parent.mkdir(parents=True, exist_ok=True)
    done = load_answers(path, answered_only=True)
    todo = [q for q in qs if q["id"] not in done]
    print(f"{model}{' (tools)' if tools else ''}: {len(qs)} questions, {len(done)} cached, "
          f"{len(todo)} to ask", flush=True)
    if tools:
        mirror.catalogue(mirror.MIRROR)              # warm the index once, not per thread
    lock = threading.Lock()
    with path.open("a", encoding="utf-8") as fh, cf.ThreadPoolExecutor(max_workers=jobs) as pool:
        # as_completed, never map: map yields in order, so one slow call holds back every
        # finished answer behind it - with a thinking model that can be a 12-minute stall with
        # nothing written and nothing to resume from.
        for n, fut in enumerate(cf.as_completed([pool.submit(ask, model, q, tools) for q in todo]), 1):
            with lock:
                fh.write(json.dumps(fut.result(), ensure_ascii=False) + "\n")
                fh.flush()
            if n % 25 == 0:
                print(f"  {n}/{len(todo)}", flush=True)
    return path


# ---------------------------------------------------------------------------- scoring

def norm(term: str) -> str:
    t = " ".join(str(term or "").lower().split())
    return re.sub(r"^(a|an|the)\s+", "", t).rstrip(".")


def dataset_words(q: dict) -> set[str]:
    return {norm(w) for s in ("gadm", "ne", "ovt")
            for w in q["what_each_dataset_calls_them"].get(s, {})}


def bucket(units: int) -> str:
    return next(label for lo, hi, label in BUCKETS if lo <= units <= hi)


def score(gate: dict[str, dict], answers: dict[str, dict]) -> dict:
    """Agreement with the researched categories. **Hard** is the part that informs: questions whose answer is no
    dataset's own word, where the research departed from the data. **Parroted** is the control:
    how often the model returned a dataset's word at all."""
    t = collections.Counter()
    by_bucket: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0])
    misses = []
    for qid, q in gate.items():
        a = answers.get(qid)
        if a is None:
            continue
        known, got = norm(q["KNOWN_ANSWER"]), norm(a["term"])
        hit, hard = got == known, known not in dataset_words(q)
        t["n"] += 1
        t["hit"] += hit
        t["hard_n"] += hard
        t["hard_hit"] += hard and hit
        t["parroted"] += got in dataset_words(q)
        t["bad_quote"] += bool(a.get("unsupplied_quotes"))
        t["cost"] += a.get("cost") or 0
        b = by_bucket[bucket(q["units"])]
        b[0] += hit
        b[1] += 1
        if not hit:
            misses.append((qid, q["units"], known, got, a.get("confidence", ""), hard))
    return {"tally": dict(t), "by_bucket": dict(by_bucket), "misses": misses}


def unanimity(gate: dict[str, dict], models: dict[str, dict]) -> dict:
    """How often a set of models agreeing is right - the test of whether their agreement is
    evidence. It was not: four cheap models unanimous were right 88.4% of the time (121 of 168, on
    2026-09-20)."""
    shared = set(gate).intersection(*(set(a) for a in models.values()))
    agreed = right = 0
    for qid in shared:
        terms = {norm(a[qid]["term"]) for a in models.values()}
        if len(terms) == 1:
            agreed += 1
            right += terms.pop() == norm(gate[qid]["KNOWN_ANSWER"])
    return {"shared": len(shared), "unanimous": agreed, "right": right}


def report(out: Path = OUT, min_answers: int = 100) -> None:
    gate = {q["id"]: q for q in (json.loads(l) for l in (out / "gate.jsonl").open(encoding="utf-8"))}
    live = [json.loads(l) for l in (out / "questions.jsonl").open(encoding="utf-8")]
    shape = collections.Counter(bucket(q["units"]) for q in live)
    models = {p.stem.split("--", 1)[1]: load_answers(p)
              for p in sorted((out / "answers").glob("gate--*.jsonl"))}
    models = {m: a for m, a in models.items() if len(a) >= min_answers}
    print(f"{'model':<44} {'overall':>13} {'hard':>13} {'parrot':>7} {'bad q':>6} "
          f"{'live est':>9} {'cost':>8}")
    for m, a in sorted(models.items()):
        s = score(gate, a)
        t, bb = s["tally"], s["by_bucket"]
        est = sum(shape[b] * bb[b][0] / bb[b][1] for b in shape if bb.get(b, [0, 0])[1])
        cov = sum(shape[b] for b in shape if bb.get(b, [0, 0])[1]) or 1
        print(f"{m:<44} {t['hit']:>4}/{t['n']:<3} {t['hit'] / t['n']:4.0%}  "
              f"{t['hard_hit']:>3}/{t['hard_n']:<3} {t['hard_hit'] / max(t['hard_n'], 1):4.0%}  "
              f"{t['parroted']:>6} {t['bad_quote']:>6} {est / cov:8.0%} ${t['cost']:7.3f}")
    print("\n'live est': accuracy by group size, reweighted to the live set's shape - the gate is "
          "dominated by one-unit oddities the live set barely has")
    for size in range(2, len(models) + 1):
        for combo in itertools.combinations(sorted(models), size):
            u = unanimity(gate, {m: models[m] for m in combo})
            if u["unanimous"]:
                print(f"  unanimous {u['unanimous']:>3}/{u['shared']:<3} right "
                      f"{u['right'] / u['unanimous']:5.1%}  {' + '.join(combo)}")


def triage(out: Path = OUT) -> Path:
    """The live answers as a list a person can work through, as TSV for a spreadsheet:
    `confirms` (every model agrees with the card), `flags` (every model agrees on another term),
    `split` (they disagree), `thin` (one gave nothing), plus any model's own escalation."""
    qs = {q["id"]: q for q in (json.loads(l) for l in (out / "questions.jsonl").open(encoding="utf-8"))}
    models = {p.stem.split("--", 1)[1]: load_answers(p)
              for p in sorted((out / "answers").glob("questions--*.jsonl"))}
    rows = []
    for qid, q in sorted(qs.items()):
        today = norm(qid.split("::", 1)[1].replace("_", " "))
        terms = {m: norm(a.get(qid, {}).get("term", "")) for m, a in models.items()}
        given = [t for t in terms.values() if t]
        state = ("thin" if len(given) < len(models) else "split" if len(set(given)) > 1
                 else "confirms" if given and given[0] == today else "flags")
        escalated = [m for m, a in models.items() if a.get(qid, {}).get("escalate")]
        questions = [_flat(a[qid].get("open_question", "")) for m, a in models.items()
                     if a.get(qid, {}).get("open_question")]
        rows.append({"state": state, "id": qid, "iso3": q["country_iso3"], "units": q["units"],
                     "term_today": today, **terms, "escalated_by": " ".join(escalated),
                     "open_question": " | ".join(questions)[:600]})
    path = out / "triage.tsv"
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["state"], delimiter="\t",
                           lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    return path


def main(argv: list[str] | None = None) -> int:
    """Put the category research to a model, and score it against the categories already researched."""
    import argparse
    ap = argparse.ArgumentParser(prog="categoryread", description=main.__doc__)
    ap.add_argument("--bundle", action="store_true", help="write gate.jsonl and questions.jsonl")
    ap.add_argument("--ask", choices=("gate", "questions"), help="ask a model every question in a set")
    ap.add_argument("--model", help="an OpenRouter model id, e.g. anthropic/claude-opus-5")
    ap.add_argument("--tools", action="store_true", help="let the model read the mirror, and the web")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--score", action="store_true", help="score every model's gate answers")
    ap.add_argument("--triage", action="store_true", help="write triage.tsv from the live answers")
    args = ap.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    if args.bundle:
        gate, live = bundle()
        for name, recs in (("gate", gate), ("questions", live)):
            (OUT / f"{name}.jsonl").write_text(
                "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs), encoding="utf-8")
            print(f"{name:>10}: {len(recs):>4} questions, {sum(r['units'] for r in recs):>5} units")
    if args.ask:
        if not args.model:
            ap.error("--ask needs --model")
        if not KEYFILE.exists():
            ap.error(f"{KEYFILE} is missing; it is gitignored and never committed")
        print(f"wrote {run(args.ask, args.model, args.tools, args.jobs)}")
    if args.score:
        report()
    if args.triage:
        print(f"wrote {triage()}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
