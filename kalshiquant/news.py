"""News watchlist, sentiment and events for whatever the project is tracking. A hypothesis under test, never advice.
python -m kalshiquant.news setup   download the FinBERT weights once (438 MB), pinned and hash-checked
python -m kalshiquant.news once    read every feed now and write data/state/news.json
python -m kalshiquant.news run     keep doing that every 5 minutes
python -m kalshiquant.news stop    ask a running copy to finish and exit

Feed text is untrusted: feeds are parsed and scored in separate short-lived processes in .venv-nlp, and nothing in them is followed.
The plan for testing this against prices is in docs/experiments/news.md."""
import fcntl, hashlib, html, ipaddress, json, os, re, shutil, signal, subprocess, sys, threading, time, zlib
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from . import pid
from .config import DATA, ROOT, STATE
from .names import TEAM

DIR, VIEW, PID, WATCH = DATA / "news", STATE / "news.json", STATE / "news.pid", DATA / "watchlist.json"
STORIES, QUOTES, HTTP, COLLEGE, MODEL = (DIR / x for x in ("stories.jsonl", "quotes.jsonl", "http.json", "college.json", "finbert"))
NLP = ROOT / ".venv-nlp" / "bin" / "python"
AGENT = "news-rss-reader/1.0"
DAY, KEEP = 86400, 9 * 86400
MAX_FEED, MAX_LOGS, MIN_FREE = 2_000_000, 500e6, 20e9
AUTO_CAP, COLLEGE_CAP = 120, 20
# A story counts as positive from +CUT and negative from -CUT. A change must also be larger than its own standard error.
CUT, STEP = .15, .20
PERIOD = {"finance": (DAY, 5), "sports": (3 * DAY, 3)}  # length of each period, and the fewest distinct scored stories in both
AFTER = (0, 5, 15, 60)  # minutes after a story is first seen
LATE = 180  # a quote this many seconds late is marked

# (name, what it covers, address, seconds between polls). Terms and robots.txt checked 2026-12-29, see the plan.
SOURCES = [
    ("Pro Football Rumors", "NFL", "https://www.profootballrumors.com/feed", 300),
    ("NFL Trade Rumors", "NFL", "https://nfltraderumors.co/feed/", 300),
    ("Hoops Rumors", "NBA", "https://www.hoopsrumors.com/feed", 300),
    ("Pro Hockey Rumors", "NHL", "https://www.prohockeyrumors.com/feed", 300),
    ("NCAA", "College basketball", "https://www.ncaa.com/news/basketball-men/d1/rss.xml", 900),
    ("NewsBTC", "finance", "https://www.newsbtc.com/feed/", 300),
    ("Bitcoinist", "finance", "https://bitcoinist.com/feed/", 300),
    ("Ethereum Foundation", "finance", "https://blog.ethereum.org/en/feed.xml", 1800),
    ("Federal Reserve", "finance", "https://www.federalreserve.gov/feeds/press_all.xml", 900),
    ("CFTC", "finance", "https://www.cftc.gov/RSS/RSSGP/rssgp.xml", 1800),
]
# GDELT lists headlines and links from news sites worldwide, one small file a minute. It asks people to use these files instead of its search service.
WEB, WEB_URL = "Web headlines (GDELT)", "https://data.gdeltproject.org/gdeltv5/weblegacy/ngrams/%Y%m%d%H%M00.toc.json.gz"

FINBERT = "https://huggingface.co/ProsusAI/finbert/resolve/0bc2ac10dda6929bcb1f77ccc43c7ec5c424f031/"
FILES = {  # sha256; no pickle, .bin, .h5 or msgpack file is ever fetched
    "model.safetensors": "e5897858ff819aad7629b96ce521ae5477952d03634ef5dd30ed2d76357a9f00",
    "config.json": "f6449ddda85eb726207a40be59c0cd3bd4b142ccb27298d5e45f9ae3396b1abe",
    "vocab.txt": "07eced375cec144d27c900241f3e339478dec958f92fddbc551f295c992038a3",
    "tokenizer_config.json": "ffc7913f6084b138dad68de5a0c2f0ee25ac983709260901e01f53be5796b9d9",
    "special_tokens_map.json": "303df45a03609e4ead04bc3dc1536d0ab19b5358db685b6f3da123d05ec200e3"}

NFL = dict(ARI="Arizona Cardinals", ATL="Atlanta Falcons", BAL="Baltimore Ravens", BUF="Buffalo Bills", CAR="Carolina Panthers", CHI="Chicago Bears",
           CIN="Cincinnati Bengals", CLE="Cleveland Browns", DAL="Dallas Cowboys", DEN="Denver Broncos", DET="Detroit Lions", GB="Green Bay Packers",
           HOU="Houston Texans", IND="Indianapolis Colts", JAX="Jacksonville Jaguars", KC="Kansas City Chiefs", LV="Las Vegas Raiders",
           LAC="Los Angeles Chargers", LA="Los Angeles Rams", MIA="Miami Dolphins", MIN="Minnesota Vikings", NE="New England Patriots",
           NO="New Orleans Saints", NYG="New York Giants", NYJ="New York Jets", PHI="Philadelphia Eagles", PIT="Pittsburgh Steelers",
           SF="San Francisco 49ers", SEA="Seattle Seahawks", TB="Tampa Bay Buccaneers", TEN="Tennessee Titans", WAS="Washington Commanders")
NBA = dict(ATL="Atlanta Hawks", BOS="Boston Celtics", BKN="Brooklyn Nets", CHA="Charlotte Hornets", CHI="Chicago Bulls", CLE="Cleveland Cavaliers",
           DAL="Dallas Mavericks", DEN="Denver Nuggets", DET="Detroit Pistons", GSW="Golden State Warriors", HOU="Houston Rockets", IND="Indiana Pacers",
           LAC="Los Angeles Clippers", LAL="Los Angeles Lakers", MEM="Memphis Grizzlies", MIA="Miami Heat", MIL="Milwaukee Bucks",
           MIN="Minnesota Timberwolves", NOP="New Orleans Pelicans", NYK="New York Knicks", OKC="Oklahoma City Thunder", ORL="Orlando Magic",
           PHI="Philadelphia 76ers", PHX="Phoenix Suns", POR="Portland Trail Blazers", SAC="Sacramento Kings", SAS="San Antonio Spurs",
           TOR="Toronto Raptors", UTA="Utah Jazz", WAS="Washington Wizards")
NHL = dict(ANA="Anaheim Ducks", BOS="Boston Bruins", BUF="Buffalo Sabres", CGY="Calgary Flames", CAR="Carolina Hurricanes", CHI="Chicago Blackhawks",
           COL="Colorado Avalanche", CBJ="Columbus Blue Jackets", DAL="Dallas Stars", DET="Detroit Red Wings", EDM="Edmonton Oilers",
           FLA="Florida Panthers", LA="Los Angeles Kings", MIN="Minnesota Wild", MTL="Montreal Canadiens", NSH="Nashville Predators",
           NJ="New Jersey Devils", NYI="New York Islanders", NYR="New York Rangers", OTT="Ottawa Senators", PHI="Philadelphia Flyers",
           PIT="Pittsburgh Penguins", SJ="San Jose Sharks", SEA="Seattle Kraken", STL="St. Louis Blues", TB="Tampa Bay Lightning",
           TOR="Toronto Maple Leafs", UTA="Utah Mammoth", VAN="Vancouver Canucks", VGK="Vegas Golden Knights", WSH="Washington Capitals", WPG="Winnipeg Jets")
LEAGUE = {"NFL": NFL, "NBA": NBA, "NHL": NHL}
CODE = {"NFL": {"JAC": "JAX"}, "NBA": {"GS": "GSW", "NO": "NOP", "NY": "NYK", "SA": "SAS", "PHO": "PHX"},
        "NHL": {"LAK": "LA", "NJD": "NJ", "SJS": "SJ", "TBL": "TB", "WAS": "WSH", "VEG": "VGK", "MON": "MTL", "CLB": "CBJ"}}
TWO = ("Trail Blazers", "Red Wings", "Maple Leafs", "Blue Jackets", "Golden Knights")
SHORT = {"Tampa Bay Buccaneers": ["Bucs"], "San Francisco 49ers": ["Niners"], "New England Patriots": ["Pats"], "Jacksonville Jaguars": ["Jags"],
         "Minnesota Timberwolves": ["Wolves"], "Cleveland Cavaliers": ["Cavs"], "Dallas Mavericks": ["Mavs"], "Philadelphia 76ers": ["Sixers"],
         "Portland Trail Blazers": ["Blazers"], "Los Angeles Clippers": ["LA Clippers"], "Los Angeles Lakers": ["LA Lakers"],
         "Toronto Maple Leafs": ["Leafs"], "Montreal Canadiens": ["Habs"], "Washington Capitals": ["Caps"], "Colorado Avalanche": ["Avs"]}
# What shows that a general headline is about that sport. "football" is left out, because abroad it means soccer.
WORDS = {"NFL": r"NFL|quarterbacks?|touchdowns?|QB|wide receivers?|running backs?|Super Bowl|linebackers?",
         "NBA": r"NBA|point guard|rebounds|three-pointers?", "NHL": r"NHL|goaltender|goalie|Stanley Cup|power play",
         "College basketball": r"college basketball|[Mm]en's basketball|March Madness|NCAA",
         "Crypto": r"[Cc]rypto\w*|[Bb]itcoin|[Tt]okens?|[Bb]lockchain|ETFs?|DeFi|[Ss]takers?|[Ss]taking"}
COINS = {"BTC": ("Bitcoin", ["bitcoin", "BITCOIN"], ["BTC"], r"Cash\b|SV\b|Gold\b|Magazine\b|Depot\b|Well\b|\.com\b"),
         "ETH": ("Ethereum", ["ethereum", "ETHEREUM"], ["ETH", "Ether", "ether"], r"Classic\b|Z[uü]rich\b")}
stopped = threading.Event()


# ---------- text ----------
class Plain(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        self.skip += tag in ("script", "style")
        self.out.append(" ")

    def handle_endtag(self, tag):
        self.skip -= tag in ("script", "style") and self.skip > 0
        self.out.append(" ")

    def handle_data(self, d):
        if not self.skip:
            self.out.append(d)


def clean(s, n):
    """Plain text of at most n characters: no tags, no control or direction-changing characters."""
    p = Plain()
    p.feed(str(s or "")[:20000])
    p.close()
    t = "".join(c if c.isprintable() else " " for c in html.unescape("".join(p.out)))
    t = re.sub(r"<[a-zA-Z/!][^>]*>", " ", t)  # tags that were escaped twice
    t = re.sub(r"\s+([,.;:!?])", r"\1", " ".join(t.split()))
    return t if len(t) <= n else t[:n - 1].rsplit(" ", 1)[0] + "…"


def link(u):
    """The address without tracking parts, or None unless it is an ordinary http or https link."""
    try:
        p = urlsplit(str(u or "").strip())
        if p.scheme not in ("http", "https") or not p.hostname or "." not in p.hostname or p.username or p.password:
            return None
        q = urlencode([(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith(("utm_", "ref"))])
        out = urlunsplit((p.scheme, p.netloc.lower(), p.path, q, ""))
    except ValueError:
        return None
    return out if len(out) <= 500 and out.isprintable() and not re.search(r"[\s<>\"']", out) else None


def norm(s):
    """Same spelling for A.J. and AJ, Jr. and Jr, curly and straight quotes."""
    s = s.translate(str.maketrans("’‘“”‐‑", "''\"\"--"))
    s = re.sub(r"\b([A-Z])\.(?=[A-Z]\b)", r"\1", s)
    return re.sub(r"\b([A-Z]{1,3}|Jr|Sr|St)\.(?!\w)", r"\1", s)


def when(s):
    for f in (parsedate_to_datetime, lambda x: datetime.fromisoformat(x.replace("Z", "+00:00"))):
        try:
            d = f(s.strip())
            return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()
        except (ValueError, TypeError, AttributeError, OverflowError, IndexError):
            pass


# ---------- sports events ----------
R = lambda s: re.compile(s, re.I)
NO = r"(?:not|won't|isn't|never|no longer|cannot|can't|doesn't|didn't|aren't|wasn't|unlikely to|without)"
WAIT = r"(?:in|for|after)? ?(?:at least |about |roughly |up to )?(?:an?|one|two|three|four|five|six|several|multiple|\d+(?:-\d+)?)(?:-to-\w+)? (?:more )?(?:weeks?|months?|games?)"
RULES = [  # first match wins
    ("", R(r"\bno[- ]trade clause|\btrade (?:deadline|rumou?rs|value|candidates?|targets?|block|market|request)|\binjury (?:history|report roundup)|\bhall of fame|\binvestigat\w+|\blawsuits?\b|\bcover(?:ed)?[- ]up\b")),
    ("", R(r"\bavoids? (?:\w+ ){0,3}(?:suspension|discipline)|\b(?:no|not facing(?: a)?|could face(?: a)?|may face(?: a)?) suspension|\bappeals? (?:\w+ ){0,2}suspension")),
    ("suspension: ended", R(r"\breinstate[ds]?\b|\breturns? from (?:\w+ ){0,2}suspension|\bsuspension (?:lifted|overturned|rescinded|ends)")),
    ("suspension", R(r"\bsuspend(?:ed|s)?\b|\bsuspension\b")),
    ("", R(rf"\b{NO} (?:rule|ruling) out\b|\b{NO} (?:trad(?:e|ing))\b")),
    ("injury: questionable", R(rf"\b{NO} (?:be |been |yet )*ruled out\b|\b{NO} (?:expected to |able to )?practic(?:e|ing)\b")),
    ("injury: returning", R(rf"\b{NO} (?:be )?(?:expected to |likely to |going to )?(?:miss|be sidelined|require surgery|need surgery|be out)\b|\b{NO} (?:be )?(?:placed on (?:IR|injured reserve))"
                            r"|\b(?:taken|comes?|came|back) off (?:the )?(?:IR|injured reserve)|\bremoved from (?:the )?injury report|\bavoids? (?:IR|injured reserve|surgery|missing)")),
    ("", R(r"\bavoids? (?:\w+ ){0,4}injur(?:y|ies)|\bavoids? (?:\w+ ){0,2}(?:tear|fracture|break)|\bnot (?:\w+ ){0,2}(?:injured|serious)")),
    ("injury: out", R(rf"\b{NO} (?:be )?(?:expected to |likely to |going to |able to |yet )?(?:play|return|suit up|dress|start|ready|available|active|cleared|activated?|be activated|happen)\b")),
    ("injury: out", R(rf"\breturns?\b[^;]*? {WAIT}\b|\breturn (?:\w+ ){{0,3}}(?:delayed|pushed back)|\b(?:suffers?|has|had) (?:a )?setback")),
    ("injury: returning", R(r"\bactive (?:for|vs|against|despite|tonight|\w+day)\b")),
    ("injury: questionable", R(r"\b(?:whether to|could be|may be|might be|considering) (?:shut(?:ting)? \w*|placed on|ruled out)")),
    ("injury: doubtful", R(r"\bdoubtful\b|\bweek[- ]to[- ]week\b|\b(?:likely|expected) to miss\b(?! (?:the )?(?:rest|remainder|season))|\bunlikely (?:to play|for)\b")),
    ("injury: questionable", R(r"\bquestionable\b|\bday[- ]to[- ]day\b|\bgame[- ]time decision|\b(?:could|may|might|hopes? to|aims? to|hoping to) (?:return|play|miss)\b|\buncertain for\b|\blimited in practice")),
    ("injury: out", R(rf"\b(?:ruled?|rules|ruling) out\b(?! (?:trad|return|play))|\bdone for (?:the )?(?:season|year)|\bout for (?:the )?(?:season|year|\w+day|game|week|rest|remainder|at least|\d)|\bout indefinitely|\bout (?:{WAIT})|\b(?:will|to|set to|could) (?:also )?miss\b"
                      r"|\b(?:season|career)-ending|(?<!sell )(?<!sold )(?<!blow )(?<!all )(?<!lash )\bout\b(?= (?:tonight|sunday|monday|tuesday|wednesday|thursday|friday|saturday|vs|against|with|due|week|this (?:week|season|month))\b)"
                      r"|\bshut(?:s|ting)? (?:\w+ ){0,5}down\b|\b(?:on|to|hits?|land(?:s|ed)? on) (?:the )?(?:IR|LTIR|injured reserve|injured list)\b"
                      r"|\btorn? (?:his )?(?:ACL|achilles|meniscus|MCL)|\btears? (?:\w+ ){0,2}(?:ACL|achilles|meniscus|MCL|pectoral|biceps)|\bto undergo (?:\w+ ){0,4}surgery|\bundergoes (?:\w+ ){0,4}surgery|\bsidelin(?:e|es|ed)\b|\bis out\b|\bremains? out\b")),
    ("injury: returning", R(r"\b(?:expected|set|likely|cleared|ready|on track|slated|able|plans?|returns?|good) to (?:return|play|start|practice|suit up|go)\b|\bactivat(?:e|es|ed|ing)\b|\breturns? (?:from (?:\w+ ){0,3}(?:injury|IR|surgery|absence|concussion)|to (?:practice|lineup|action|ice|the (?:lineup|ice|court|field)))"
                            r"|\bcleared\b|\bfull(?:y)? (?:participant|practice)|\bback (?:in (?:the )?lineup|at practice)|\bto return\b")),
    ("trade", R(r"\btraded\b|\bacquir(?:e|es|ed|ing) .+ (?:from|in (?:a )?trade)\b|\b(?:trade|trades|deal|deals) .+ to (?:the )?(?-i:[A-Z])|\btrades? for (?-i:[A-Z])|\bin trade with\b")),
    ("weather", R(r"\b(?:blizzard|snowstorm|winter storm|heavy snow|high winds|lake-effect snow|weather (?:delay|forecast|advisory))\b|\bpostponed\b|\b(?-i:snow|rain|winds?)\b.*\b(?:forecast|expected)\b")),
    ("injury", R(r"\binjur(?:y|ies|ed|es|ing)\b(?! (?:notes|updates?|report))|\b(?:broken|fractured|sprained|strained|torn) (?:\w+ ){0,2}(?:thumb|hand|wrist|finger|foot|ankle|toe|leg|rib|collarbone|hamstring|knee|jaw|shoulder)\b|\b(?:suffers?|suffered|sustains?|sustained) .*(?:sprain|strain|fracture|concussion|break|broken|tear|soreness)|\bconcussion protocol\b|\bleaves? game\b")),
]
MAYBE = R(r"\b(?:could|should|may|might|would|considering|exploring|explore|interested|interest|not|won't|rumou?rs?|talks|wants?|discuss(?:ed|es)?|if|mock|proposals?|ideas?|potential|possible|floats?|linked|analyst)\b")
MOOD = {"injury: out": -1, "suspension": -1, "injury: doubtful": -.7, "injury": -.6, "injury: questionable": -.4, "injury: returning": 1, "suspension: ended": 1}
ROUNDUP = R(r"\bnotes\b|\bupdates\b|\btransactions\b|\bmailbag\b|\bpoll\b|\blatest: |\brumors: |^and-ones|\bscenarios\b|\brankings?\b|\bfree agent stock|\bdraft order\b|\bpreview\b|\bstart 'em\b|\bfantasy\b|\bpredictions?\b|\bodds\b|\bbest bets?\b|\bpicks?\b|\bhow to watch\b|\binjury report\b|\binjuries: ")


def event(text):
    """What a headline says happened, by fixed rules, or None. Roundups get none, because they cover many players."""
    t = norm(text)
    if ROUNDUP.search(t):
        return None
    for part in re.split(r"[;|?!]| [-–—] |(?<=[a-z])\. |, but | but ", t):
        for name, rx in RULES:
            if rx.search(part) and not (name == "trade" and MAYBE.search(part)):
                if name:
                    return name
                break
    return None


JUNK = R(r"\s*(?:tags?|topics?|category|archives?|author|page \d+)\s*[:|]|.*\b(?:quiz|crossword|horoscopes?)\b")  # index pages, not stories


OLD = ("digbycourier.ca",)  # republishes years-old wire stories with today's date


def stale(title, url, now):
    """GDELT sometimes lists old pages as new. An earlier year in the headline or an old date in the address gives them away."""
    year = time.gmtime(now).tm_year
    ys = [int(y) for y in re.findall(r"\b(20[012]\d)\b", title)]
    m = re.search(r"/(20\d\d)[/-](\d\d?)(?:[/-](\d\d?))?(?=[/-])", url)
    return (urlsplit(url).hostname or "").removeprefix("www.") in OLD or bool(ys and max(ys) < year) or bool(m and (int(m[1]) - 1970) * 365.25 + (int(m[2]) - 1) * 30.44 + int(m[3] or 28) < now / DAY - 12)


# ---------- names ----------
def nick(full):
    return next((t for t in TWO if full.endswith(t)), full.split()[-1])


def team(sport, full):
    return dict(name=full, group=sport, strong=[full], weak=[nick(full)] + SHORT.get(full, []), kind="team")


def coin(c):
    full, strong, weak, after = COINS[c]
    return dict(name=full, group="Crypto", strong=[full] + strong, weak=weak, after=after, kind="coin", coin=c)


def alias_rx(names, after=None):
    a = "|".join(re.escape(norm(x)) for x in sorted(names, key=len, reverse=True))
    return re.compile(rf"(?<![\w-])(?:{a})(?!\w)(?!-(?!backed|linked|based)\w)" + (rf"(?!\s*(?:{after}))" if after else "")) if a else None


BEFORE = "North South East West Northern Southern Eastern Western Central Middle New San Mount Coastal Upper UNC Texas Little".split()
NEXT = r"State|St\b|Tech|A&M|A & M|Christian|Southern|Central|Baptist|International|Wesleyan|City|Valley|Upstate|Atlantic|Gulf|Poly|Monroe|Marymount|Greensboro|Wilmington|Asheville|Lutheran|Northern|Eastern|Western|-|\("


def compiled(it):
    """Adds the patterns. `strong` counts anywhere, `weak` only in that subject's news, `with` names back up a player's name."""
    if it["kind"] == "college":
        n = norm(it["strong"][0])
        not_before = "".join(rf"(?<!\b{b} )" for b in BEFORE)
        return it | {"rs": None, "rt": None, "rw": re.compile(rf"{not_before}(?<![\w-]){re.escape(n)}(?!\w)(?!\s*(?:{NEXT}))")}
    return it | {"rs": alias_rx(it["strong"], it.get("after")), "rw": alias_rx(it.get("weak", []), it.get("after")), "rt": alias_rx(it.get("with", []))}


def match(items, title, summary="", about="web"):
    """Names of the tracked items a story is about, and those named in its title. `about` is a sport, "finance" or "web" (anything).
    Teams, colleges and coins must be in the title. Players and the user's own entries may also be in the summary."""
    t, s = norm(title), norm(summary)
    both, ctx, out = t + " \n " + s, {}, []
    for it in items:
        k, kind = it["group"], it["kind"]
        if k in WORDS and about in WORDS and about != k and not (kind == "team" and it["rs"].search(t)):
            continue  # a hockey story is not about a football player of the same name
        if k in WORDS and k not in ctx:
            ctx[k] = about == k or (k == "Crypto" and about == "finance") or bool(re.search(rf"\b(?:{WORDS[k]})\b", both))
        near = both if kind in ("player", "user") else t
        hit = it["rs"] and it["rs"].search(near)
        if hit and kind == "player":
            backed = it["rt"] and it["rt"].search(both)
            hit = hit if backed or (ctx[k] and not it.get("shared")) else None
        if not hit and it["rw"]:
            hit = (ctx.get(k) or kind == "user") and it["rw"].search(near)
        if hit:
            out.append((it["name"], bool((it["rs"] and it["rs"].search(t)) or (it["rw"] and it["rw"].search(t)))))
    return [n for n, _ in out], [n for n, x in out if x]


# ---------- watchlist ----------
def load(path, default):
    try:
        v = json.loads(path.read_text())
        return v if isinstance(v, type(default)) else default
    except (FileNotFoundError, ValueError):
        return default


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(obj, allow_nan=False))
    tmp.replace(path)


def watch_read():
    d = load(WATCH, {})
    ok = lambda x: isinstance(x, str) and 0 < len(x) <= 60
    add = [dict(name=x["name"], aliases=[a for a in x.get("aliases") or [] if ok(a)][:10]) for x in d.get("add") or []
           if isinstance(x, dict) and ok(x.get("name"))][:50]
    return dict(add=add, hidden=[x for x in d.get("hidden") or [] if ok(x)][:500])


def tidy(s, what="name"):
    s = " ".join(str(s or "").replace("’", "'").split())
    if not 2 <= len(s) <= 60:
        raise ValueError(f"Each {what} must be 2 to 60 characters long.")
    if not re.fullmatch(r"[^\W_][\w .,'&$+/()-]*", s) or not s.isprintable():
        raise ValueError(f"A {what} can use letters, numbers, spaces and simple punctuation, and must start with a letter or number.")
    return s


def known(name):
    """A team or coin the tables know, from its full name or a nickname only one team has. Raises ValueError if it could be several."""
    n = name.casefold()
    for full, a, b, _ in COINS.values():
        if n in {x.casefold() for x in [full] + a + b}:
            return full
    hits = [f for t in LEAGUE.values() for f in t.values() if n in [f.casefold(), nick(f).casefold()] + [a.casefold() for a in SHORT.get(f, [])]]
    full = [f for f in hits if f.casefold() == n]
    if len(full or hits) > 1:
        raise ValueError(f"{name} could be " + " or ".join(hits) + ". Enter the full name.")
    return (full or hits or [None])[0]


def automatic_names():
    return {x["name"].casefold(): x["name"] for x in load(VIEW, {}).get("items") or [] if isinstance(x, dict) and x.get("name")}


class locked:
    """One change at a time, also between the website and the news reader."""
    def __enter__(self):
        WATCH.parent.mkdir(parents=True, exist_ok=True)
        self.f = open(WATCH.with_suffix(".lock"), "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)

    def __exit__(self, *_):
        self.f.close()


def watch_list():
    """The user's own entries, then the automatic ones they hid."""
    w = watch_read()
    return [x | {"hidden": False} for x in w["add"]] + [dict(name=x, aliases=[], hidden=True) for x in w["hidden"]]


def watch_add(name, aliases=()):
    """Pin a name, or bring back a hidden automatic one."""
    name = tidy(name)
    if len(aliases or ()) > 10:
        raise ValueError("Use at most 10 aliases.")
    aliases = list(dict.fromkeys(tidy(a, "alias") for a in aliases or ()))
    if any(len(a) < 3 and not a.isupper() for a in [name] + aliases):
        raise ValueError("A two-letter name must be in capitals, or it would match ordinary words.")
    with locked():
        w = watch_read()
        hid = next((x for x in w["hidden"] if x.casefold() == name.casefold()), None)
        name = hid or known(name) or automatic_names().get(name.casefold(), name)
        was = name in w["hidden"]
        w["hidden"] = [x for x in w["hidden"] if x != name]
        old = next((x for x in w["add"] if x["name"].casefold() == name.casefold()), None)
        if old:
            old["aliases"] = aliases or old["aliases"]
        elif aliases or not was:
            if len(w["add"]) >= 50:
                raise ValueError("The watchlist is full at 50 names. Remove one first.")
            w["add"].append(dict(name=name, aliases=aliases))
        save(WATCH, w)


def watch_remove(name):
    """Unpin the user's own entry, or hide an automatic one."""
    name = tidy(name)
    with locked():
        w = watch_read()
        same = lambda x: x.casefold() == name.casefold()
        if any(same(x["name"]) for x in w["add"]):
            w["add"] = [x for x in w["add"] if not same(x["name"])]
        elif not any(same(x) for x in w["hidden"]):
            auto = automatic_names().get(name.casefold())
            if not auto:
                raise ValueError(f"{name} is not on the watchlist.")
            w["hidden"].append(auto)
        save(WATCH, w)


def base(name):
    return re.sub(r" (?:Jr|Sr|II|III|IV|V)$", "", norm(name))


def shared_names():
    """Names more than one recent NFL player has (ignoring Jr. and III), or None if the roster file is missing."""
    try:
        import pandas as pd
        p = pd.read_parquet(DATA / "raw" / "nflverse" / "players.parquet", columns=["display_name", "last_season", "gsis_id"])
    except (ImportError, OSError):
        return None
    p = p[p.last_season >= p.last_season.max() - 12].drop_duplicates("gsis_id")  # recent retirees still make news
    b = p.display_name.map(base)
    return set(b[b.duplicated(keep=False)])


def nfl_items(rows, now, shared):
    """Teams and players with an open contract on a game that has not finished."""
    out = {}
    for r in rows:
        if not isinstance(r, dict) or not r.get("ticker") or (r.get("kick_ts") or 0) < now - 3.5 * 3600:
            continue
        m = re.fullmatch(r"(.*?)(: .*)? \((\w+) at (\w+)\)", r.get("title") or "")
        if not m:
            continue
        who = m[1]
        if r.get("series") == "Game winner":
            code = TEAM.get(who)
            it = team("NFL", NFL[code]) if code in NFL else None
        elif m[2]:
            tail = r["ticker"].split("-")[2]
            codes = sorted((c for g in (m[3], m[4]) for c in [g] + [k for k, v in CODE["NFL"].items() if v == g] if tail.startswith(c)), key=len)
            full = NFL.get(CODE["NFL"].get(codes[-1], codes[-1])) if codes else None
            twin = shared is None or base(who) in shared or base(who) != norm(who)
            it = dict(name=who, group="NFL", strong=[who, base(who)] if twin else [who], kind="player", shared=twin, **{"with": [full, nick(full)] + SHORT.get(full, []) if full else []})
        else:
            continue
        if it:
            it = out.setdefault(it["name"], it | dict(start=r["kick_ts"], volume=0, markets=[], why=f"open contracts on {m[3]} at {m[4]}"))
            it["markets"].append((abs((r.get("bid") or 0) + (r.get("ask") or 0) - 1), r["ticker"]))
            it["volume"] += 1
    for it in out.values():
        it["markets"] = [t for _, t in sorted(it["markets"])]  # nearest 50 cents first
    return list(out.values())


def game_items(rows, now, college):
    """Teams in the games the recorder is following."""
    out, unknown = {}, 0
    for r in rows:
        m = re.fullmatch(r"KX(NBA|NHL|NCAAMB)GAME-[A-Z0-9]+-([A-Z0-9]+)", r["ticker"])
        if not m or r["start"] < now - 3 * 3600:
            continue
        lg, code = m[1], m[2]
        if lg == "NCAAMB":
            n = college.get(r["ticker"])
            it = dict(name=f"{n} (college)", group="College basketball", strong=[n], kind="college") if n else None
        else:
            full = LEAGUE[lg].get(CODE[lg].get(code, code))
            it = team(lg, full) if full else None
        if it is None:
            unknown += 1
            continue
        old = out.get(it["name"])
        if not old or r["start"] < old["start"]:
            out[it["name"]] = it | dict(start=r["start"], volume=r["volume"], markets=[r["ticker"]], why="the recorder is following its game")
    return list(out.values()), unknown


def crypto_items(live, now):
    if now - (live.get("ts") or 0) > 2 * 3600:
        return []
    return [coin(c) | dict(start=0, volume=1e18, markets=[m["ticker"]] if m.get("close", 0) > now else [], why="live 15-minute forecasts are running")
            for c, m in (live.get("now") or {}).items() if c in COINS]


def paper_bets(auto, sim):
    """Names with an open bet in the paper simulation come first and are never cut."""
    for b in [b for a in (sim.get("accounts") or {}).values() for b in a.get("open") or [] if b.get("ticker")]:
        t = b["ticker"]
        part = t.split("-")
        for c in COINS:
            if t.startswith(f"KX{c}") and not any(x.get("coin") == c for x in auto):
                auto.append(coin(c) | dict(volume=1e18, markets=[]))
        for x in auto:
            if x.get("coin"):
                hit = t.startswith(f"KX{x['coin']}")
            elif t in x["markets"]:
                hit = True
            else:  # a spread names one team, a total concerns both
                game = next((m.split("-") for m in x["markets"] if m.startswith("KXNFLGAME-")), None) if x["group"] == "NFL" and x["kind"] == "team" else None
                hit = game and len(part) > 2 and part[1] == game[1] and t.startswith(("KXNFLSPREAD", "KXNFLTOTAL", "KXNFLGAME")) and (part[2][0].isdigit() or re.fullmatch(re.escape(game[2]) + r"\d*", part[2]))
            if hit:
                x |= dict(why="open paper bet", start=-1, markets=[t] + [m for m in x["markets"] if m != t])
    return auto


def recorded(now):
    """Newest row per sports market from the recorder's last files. Read-only."""
    try:
        import pandas as pd
        fs = [f for f in sorted((DATA / "live" / "sports_books").glob("*.parquet"))[-2:] if now - f.stat().st_mtime < 7200]
        if not fs:
            return []
        d = pd.concat([pd.read_parquet(f, columns=["ts", "ticker", "start", "volume"]) for f in fs])
        return d.sort_values("ts").drop_duplicates("ticker", keep="last").to_dict("records")
    except (ImportError, OSError, ValueError) as e:
        print(time.strftime("%F %T"), "recordings", type(e).__name__, flush=True)
        return []


def choose(auto, w, unknown=0):
    """Apply the user's hidden names, their own entries and the cap. Returns the items and a sentence on what was left out."""
    hidden = {x.casefold() for x in w["hidden"]}
    pins = {x["name"].casefold(): x for x in w["add"]}
    auto = [x for x in auto if x["name"].casefold() not in hidden]
    by = {x["name"].casefold(): x for x in auto}
    keep = sorted((x for x in auto if x["kind"] == "college"), key=lambda x: (x["start"] >= 0, -x["volume"]))[:COLLEGE_CAP]
    keep = sorted((x for x in auto if x["kind"] != "college"), key=lambda x: (x["start"], -x["volume"]))[:AUTO_CAP - len(keep)] + keep
    names, out = {x["name"] for x in keep}, []
    for k, u in pins.items():
        it = by.get(k)
        if not it:
            lg = next((s for s, t in LEAGUE.items() if u["name"] in t.values()), None)
            c = next((c for c, v in COINS.items() if v[0] == u["name"]), None)
            it = team(lg, u["name"]) if lg else coin(c) if c else dict(name=u["name"], group="Added by you", strong=[u["name"]], kind="user")
            it |= dict(markets=[], why="")
        out.append(it | dict(strong=it["strong"] + u["aliases"], pinned=True, why="you added it" + (f"; {it['why']}" if it["why"] else "")))
    out += [x | {"pinned": False} for x in keep if x["name"].casefold() not in pins]
    lost = [x["kind"] == "college" for x in auto if x["name"] not in names and x["name"].casefold() not in pins]
    bits = [f"{n} {what}" for n, what in ((sum(lost), "college teams with the least trading"), (len(lost) - sum(lost), "names in later games"),
                                          (unknown, "markets whose team name is not known")) if n]
    return [compiled(x) for x in out], "Left out: " + ", ".join(bits) + "." if bits else ""


def build(now, shared, college):
    games, unknown = game_items(recorded(now), now, college)
    auto = crypto_items(load(STATE / "crypto_live.json", {}), now) + nfl_items(load(STATE / "opportunities.json", {}).get("rows") or [], now, shared) + games
    return choose(paper_bets(auto, load(STATE / "sim.json", {})), watch_read(), unknown)


# ---------- fetching ----------
class Refused(Exception):
    pass


def fetch(http, url, hosts, headers=None, cap=MAX_FEED, sink=None):
    """GET over https from the named hosts only. Returns (status, headers, body); the body goes to `sink` if given."""
    for _ in range(4):
        p = urlsplit(url)
        if p.scheme != "https" or p.port not in (None, 443) or not any(p.hostname == h or (h[0] == "." and (p.hostname or "").endswith(h)) for h in hosts):
            raise Refused(f"address not allowed: {p.scheme}://{p.hostname}")
        with http.stream("GET", url, headers={"User-Agent": AGENT} | (headers or {})) as r:
            peer = (r.extensions["network_stream"].get_extra_info("server_addr") or [""])[0] if "network_stream" in r.extensions else ""
            if not peer or not ipaddress.ip_address(peer.split("%")[0]).is_global:
                raise Refused("the site pointed at a private address")
            if r.status_code in (301, 302, 303, 307, 308):
                url = urljoin(url, r.headers.get("location", ""))
                continue
            if r.status_code != 200:
                return r.status_code, r.headers, b""
            n, out, end = 0, [], time.monotonic() + (60 if sink is None else 3600)
            for b in r.iter_bytes():
                n += len(b)
                if n > cap or time.monotonic() > end:
                    raise Refused("the reply was too large or too slow")
                out.append(b) if sink is None else sink.write(b)
            return 200, r.headers, b"".join(out)
    raise Refused("too many redirects")


def client():
    import httpx
    return httpx.Client(timeout=20, follow_redirects=False, trust_env=False)


def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.hexdigest()


def setup():
    MODEL.mkdir(parents=True, exist_ok=True)
    with client() as http:
        for name, sha in FILES.items():
            f = MODEL / name
            if not f.exists() or digest(f) != sha:
                tmp = MODEL / (name + ".tmp")
                with open(tmp, "wb") as o:
                    code, _, _ = fetch(http, FINBERT + name, ["huggingface.co", ".hf.co", ".huggingface.co"], cap=500_000_000, sink=o)
                got = digest(tmp)
                if code != 200 or got != sha:
                    tmp.unlink()
                    sys.exit(f"{name}: HTTP {code}, sha256 {got} is not the pinned one. The file was not kept.")
                tmp.replace(f)
            print(name, "ok")


# ---------- helpers that run in .venv-nlp ----------
def parse_worker():
    """RSS or Atom on stdin, a list of plain dictionaries on stdout. No document types or entities allowed."""
    from defusedxml.ElementTree import fromstring
    out, tag = [], lambda e: e.tag.rsplit("}", 1)[-1] if isinstance(e.tag, str) else ""
    for e in fromstring(sys.stdin.buffer.read(MAX_FEED + 1), forbid_dtd=True).iter():
        if tag(e) in ("item", "entry"):
            d = {}
            for c in e:
                k, v = tag(c), "".join(c.itertext())[:20000]
                if k == "link" and not v.strip() and c.get("rel", "alternate") == "alternate":
                    v = c.get("href", "")
                d.setdefault({"description": "summary", "pubDate": "date", "published": "date", "updated": "changed"}.get(k, k), v)
            out.append({k: d.get(k, "") for k in ("title", "link", "summary", "date", "changed")})
    json.dump(out[:200], sys.stdout)


def score_worker():
    """FinBERT on a JSON list of texts: chance of positive minus chance of negative. Local files only."""
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer
    torch.set_num_threads(2)
    opts = dict(local_files_only=True, trust_remote_code=False)
    tok = AutoTokenizer.from_pretrained(MODEL, revision="0bc2ac10dda6929bcb1f77ccc43c7ec5c424f031", **opts)
    m = AutoModelForSequenceClassification.from_pretrained(MODEL, revision="0bc2ac10dda6929bcb1f77ccc43c7ec5c424f031", use_safetensors=True, **opts).eval()
    at = {v.lower(): int(k) for k, v in m.config.id2label.items()}  # the order comes from config.json

    def score(texts):
        out = []
        for i in range(0, len(texts), 16):
            with torch.inference_mode():
                p = m(**tok(texts[i:i + 16], return_tensors="pt", padding=True, truncation=True, max_length=128)).logits.softmax(-1)
            out += (p[:, at["positive"]] - p[:, at["negative"]]).tolist()
        return out
    a, b, c = score(["Profits rose sharply and beat expectations.", "Shares plunged after the company reported a heavy loss.", "The meeting takes place on Tuesday."])
    if not (a > .5 and b < -.5 and abs(c) < .3):
        sys.exit("FinBERT failed its check on obvious sentences")
    json.dump(score(json.load(sys.stdin)), sys.stdout)


def helper(job, data, timeout):
    if not NLP.exists():
        raise Refused("the .venv-nlp environment is missing")
    env = dict(PATH="/usr/bin:/bin", HOME=str(DIR), HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
               OMP_NUM_THREADS="2", TOKENIZERS_PARALLELISM="false", PYTHONDONTWRITEBYTECODE="1")
    r = subprocess.run([str(NLP), "-m", "kalshiquant.news", job], input=data, capture_output=True, timeout=timeout, cwd=ROOT, env=env)
    if r.returncode:
        raise Refused(f"{job} failed: " + (r.stderr.decode(errors="replace").strip().splitlines() or ["no message"])[-1][:200])
    return json.loads(r.stdout)


checked = []


def finbert(texts):
    if not checked:
        for n, sha in FILES.items():
            if not (MODEL / n).exists() or digest(MODEL / n) != sha:
                raise Refused("the FinBERT files are missing or changed; run: python -m kalshiquant.news setup")
        checked.append(True)
    out = helper("score", json.dumps(texts).encode(), 300)
    if len(out) != len(texts):
        raise Refused("score returned the wrong number of results")
    return [round(float(x), 4) for x in out]


# ---------- stories ----------
SMALL = set("a an the of to in on at for and or as with by from is are be will has have his her its after over into".split())


def words(t):
    return {w for w in re.findall(r"[a-z0-9$%.']+", norm(t).lower().replace("'s", "")) if w not in SMALL}


def same_story(a, b):
    """The same news from another site: mostly the same words, the same numbers and the same event."""
    x, y = words(a["title"]), words(b["title"])
    num = lambda s: {w.strip(".") for w in s if any(c.isdigit() for c in w)}
    return x == y or (len(x) > 2 and len(y) > 2 and num(x) == num(y) and a["event"] == b["event"] and len(x & y) / len(x | y) >= .7)


def story(raw, source, about, now):
    title, url = clean(raw.get("title"), 200), link(raw.get("link"))
    ts = when(raw.get("date")) or when(raw.get("changed")) or now
    if not title or not url or ts < now - 7 * DAY:
        return None
    p = urlsplit(url)
    return dict(id=hashlib.sha256((p.netloc + p.path.rstrip("/") + p.query).encode()).hexdigest()[:16], title=title, summary=clean(raw.get("summary"), 300), url=url,
                source=source if about != "web" else p.hostname.removeprefix("www."), about=about, ts=min(ts, now), seen=now, score=None, event=event(title) if about not in ("finance", "web") else None)


def kind_of(a, items):
    """Whether a story is judged as sport (event rules) or finance (FinBERT)."""
    if a["about"] == "finance":
        return "finance"
    if a["about"] != "web" or any(x["name"] in a["items"] and x["group"] in WORDS and x["group"] != "Crypto" for x in items):
        return "sports"
    if any(x["name"] in a["items"] and x["group"] == "Crypto" for x in items):
        return "finance"
    return "sports" if any(re.search(rf"\b(?:{w})\b", a["title"]) for k, w in WORDS.items() if k != "Crypto") else "finance"


def label(a):
    if a["score"] is None:
        return a["event"]
    return "positive" if a["score"] >= CUT else "negative" if a["score"] <= -CUT else "neutral"


def mood(a, it, titled, teams):
    """A story's score for one item: FinBERT for crypto and economics; for sports, fixed values for what happened to that player or team."""
    if it["name"] not in titled:
        return None
    if a["kind"] == "finance":
        return a["score"]
    if it["kind"] in ("team", "college") and teams > 1:
        return None  # unclear whose player it is
    return MOOD.get(a["event"])


def trend(points, now, period, need):
    """Latest period against the one before it. points: [(ts, score)]"""
    a, b = ([s for t, s in points if lo < t <= lo + period] for lo in (now - period, now - 2 * period))
    mean = lambda v: sum(v) / len(v)
    var = lambda v: sum((x - mean(v)) ** 2 for x in v) / max(1, len(v) - 1) / len(v)
    out = dict(score=round(mean(a), 3) if a else None, delta=None, signal="too little news")
    if min(len(a), len(b)) >= need:
        d = mean(a) - mean(b)
        big = abs(d) >= STEP and abs(d) > (var(a) + var(b)) ** .5
        out |= dict(delta=round(d, 3), signal=("more positive" if d > 0 else "more negative") if big else "steady")
    return out


def history(points, now, period):
    """The same trailing average every 6 hours for a week."""
    out = []
    for i in range(28, -1, -1):
        t = now - i * 6 * 3600
        v = [s for x, s in points if t - period < x <= t]
        if v:
            out.append(dict(ts=t, score=round(sum(v) / len(v), 3), n=len(v)))
    return out


def view(stories, items, now, sources, notes, test):
    """Everything the page needs."""
    pts, day_n, latest, feed, fin = {x["name"]: [] for x in items}, {x["name"]: 0 for x in items}, {}, [], {}
    kinds = {x["name"]: x["kind"] for x in items}
    for a in sorted(stories, key=lambda a: a["ts"]):
        if a.get("same"):
            continue
        names, titled = match(items, a["title"], a["summary"], a["about"])
        if not names:
            continue
        art = dict(title=a["title"], url=a["url"], source=a["source"], ts=a["ts"], seen=a["seen"], items=names, score=a["score"], label=label(a))
        feed.append(art)
        teams = sum(kinds[n] in ("team", "college") for n in titled)
        for it in items:
            n = it["name"]
            if n in names:
                latest[n] = art
                day_n[n] += a["ts"] > now - DAY
                m = mood(a, it, titled, teams)
                if m is not None:
                    pts[n].append((a["ts"], m))
                    fin.setdefault(n, set()).add(a["kind"])
    out = []
    for it in items:
        n = it["name"]
        k = "finance" if it["kind"] == "coin" or fin.get(n) == {"finance"} else "sports"
        out.append(dict(name=n, group=it["group"], why=it["why"], pinned=it["pinned"], articles_24h=day_n[n], **trend(pts[n], now, *PERIOD[k]),
                        latest=latest.get(n), history=history(pts[n], now, PERIOD[k][0]), markets=it["markets"][:8]))
    out.sort(key=lambda x: (not x["pinned"], "open paper bet" not in x["why"], x["group"] != "Crypto", -x["articles_24h"], -(x["latest"] or {"ts": 0})["ts"], x["name"]))
    moved = [f"{x['name']} {x['signal']}" for x in out if x["signal"].startswith("more")]
    head = f"Following {len(items)} names. {sum(a['ts'] > now - DAY for a in feed)} stories about them in the last day." + (" Changes: " + ", ".join(moved[:4]) + "." if moved else "")
    return dict(ts=now, headline=" ".join([head] + [x for x in notes if x]), sources=sources, items=out, feed=feed[::-1][:150], test=test)


# ---------- price log ----------
class Prices(threading.Thread):
    """Logs bid and ask of linked markets when a story is first seen and 5, 15 and 60 minutes later. At most 0.3 requests a second."""
    def __init__(self):
        super().__init__(daemon=True)
        self.jobs, self.lock, self.wake, self.near, self.api, self.error = [], threading.Lock(), threading.Event(), {}, None, ""

    def kalshi(self):
        if not self.api:
            from .kalshi import Kalshi, Limiter
            self.api = Kalshi()
            self.api.lim = Limiter(.3, lo=.05, hi=.3)  # the client's own limits would speed up to 18 a second
        return self.api

    def add(self, sid, seen, tickers, coins=()):
        with self.lock:
            self.jobs.append(dict(id=sid, seen=seen, tickers=list(tickers), coins=list(coins), h=0))
        self.wake.set()

    def level(self, c, now):
        """The daily "above" market priced nearest 50 cents that stays open for at least 75 minutes."""
        if c not in self.near or now - self.near[c][0] > 600:
            j = self.kalshi().get("/markets", series_ticker=f"KX{c}D", limit=1000, min_close_ts=int(now + 4500), max_close_ts=int(now + 26 * 3600))
            best = min(((abs(float(m.get("yes_bid_dollars") or 0) + float(m.get("yes_ask_dollars") or 0) - 1), m["ticker"]) for m in j["markets"] if m.get("status") == "active"), default=(1, None))
            self.near[c] = (now, best[1] if best[0] < .8 else None)
        return self.near[c][1]

    def step(self, now):
        with self.lock:
            due = [j for j in self.jobs if now >= j["seen"] + 60 * AFTER[j["h"]]]
        if not due:
            return
        for j in due:
            while j.get("coins"):
                t = self.level(j["coins"][0], now)
                j["coins"].pop(0)
                if t:
                    j["tickers"].append(t)
        want, got = sorted({t for j in due for t in j["tickers"]}), {}
        for i in range(0, len(want), 100):
            r = self.kalshi().get("/markets", tickers=",".join(want[i:i + 100]), limit=100)
            at = time.time()
            got |= {m["ticker"]: dict(ts=at, bid=float(m.get("yes_bid_dollars") or 0), ask=float(m.get("yes_ask_dollars") or 0), status=m.get("status")) for m in r["markets"]}
        rows = []
        for j in due:
            at = j["seen"] + 60 * AFTER[j["h"]]
            for t in j["tickers"]:
                q = got.get(t) or dict(ts=time.time(), bid=None, ask=None, status="not found")
                rows.append(dict(id=j["id"], ticker=t, after=AFTER[j["h"]], due=at, late=q["ts"] - at > LATE, **q))
            j["h"] += 1
        append(QUOTES, rows)
        with self.lock:
            self.jobs = [j for j in self.jobs if j["h"] < len(AFTER) and j["tickers"]]

    def run(self):
        while not stopped.is_set():
            self.wake.wait(10)
            self.wake.clear()
            try:
                self.step(time.time())
                self.error = ""
            except Exception as e:  # one failed request must not end the log
                self.fail(e)
                stopped.wait(30)

    def fail(self, e):
        if not self.error:
            print(time.strftime("%F %T"), "prices", type(e).__name__, str(e)[:200], flush=True)
        self.error = type(e).__name__


def linked(markets):
    """The four contracts to log for one name. The winner contract, which the test plan needs, always comes first."""
    return sorted(markets, key=lambda t: "GAME-" not in t)[:4]


def append(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write("".join(json.dumps(r, allow_nan=False) + "\n" for r in rows))


def read_lines(path):
    if not path.exists():
        return
    with path.open(errors="replace") as f:
        for x in f:
            try:
                yield json.loads(x)
            except ValueError:
                pass  # a line cut short by a crash


# ---------- the reader ----------
class Reader:
    def __init__(self):
        self.http, self.state, self.shared = client(), load(HTTP, {}), shared_names()
        self.stories, self.ids, self.logged, self.since = [], set(), 0, None
        now, late = time.time(), {}
        for a in read_lines(STORIES):
            if "rescore" in a:
                late[a["id"]] = a["rescore"]
            elif a.get("id"):
                self.ids.add(a["id"])
                if a.get("tickers") or a.get("coins"):
                    self.logged, self.since = self.logged + 1, self.since or a["seen"]
                if a["ts"] > now - KEEP:
                    self.stories.append(a)
        for a in self.stories:
            a["score"] = late.get(a["id"], a["score"])
        self.prices, self.scorer, self.college, self.items, self.left = Prices(), "", {}, [], ""
        recent = {a["id"]: a for a in self.stories if a["seen"] > now - 3600 - LATE and (a.get("tickers") or a.get("coins"))}
        done = {}
        for q in read_lines(QUOTES) if recent else ():
            if q.get("id") in recent:
                j = done.setdefault(q["id"], dict(id=q["id"], seen=recent[q["id"]]["seen"], tickers=[], h=0))
                j["h"] = max(j["h"], AFTER.index(q["after"]) + 1)
                j["tickers"] += [q["ticker"]] * (q["ticker"] not in j["tickers"])
        self.prices.jobs = [j for j in done.values() if j["h"] < len(AFTER)]  # carry on after a restart

    def names(self, now):
        """College names come from Kalshi once an hour at most; the recordings only hold codes."""
        c = load(COLLEGE, {})
        if now - c.get("ts", 0) > 3600 and any("NCAAMBGAME" in r["ticker"] and r["ticker"] not in c.get("names", {}) for r in recorded(now)):
            try:
                ms = self.prices.kalshi().pages("/markets", "markets", series_ticker="KXNCAAMBGAME", status="open", limit=1000)
                c = dict(ts=now, names={m["ticker"]: clean(m.get("yes_sub_title"), 50) for m in ms})
                save(COLLEGE, c)
            except Exception as e:
                self.prices.fail(e)
        self.college = c.get("names", {})

    def guarded(self, name, every, now, force, work):
        """Run one source. Failures double the wait, up to two hours, and never stop the other sources."""
        s = self.state.setdefault(name, {})
        if now < s.get("next", 0) and not (force and not s.get("fails")):
            return []
        try:
            out = work(s)
            s["gap"], s["ok"], s["next"] = now - s.get("ok", 0), now, now + every - 10
            if s.pop("fails", 0):
                print(time.strftime("%F %T"), name, "works again", flush=True)
            s.pop("error", None)
            return out
        except Exception as e:
            s["fails"] = s.get("fails", 0) + 1
            s["next"] = now + max(min(every * 2 ** min(s["fails"], 10), 7200), s.pop("wait", 0))
            s["error"] = f"{type(e).__name__}: {str(e)[:120]}"
            if s["fails"] == 1:
                print(time.strftime("%F %T"), name, s["error"], flush=True)
            return []

    def bad(self, s, code, head):
        wait = head.get("retry-after", "")
        s["wait"] = min(int(wait), DAY) if wait.isdigit() else 0
        raise Refused(f"HTTP {code}")

    def feed(self, name, about, url, now):
        def work(s):
            cond = {k: s[v] for k, v in (("If-None-Match", "etag"), ("If-Modified-Since", "changed")) if s.get(v)}
            code, head, body = fetch(self.http, url, [urlsplit(url).hostname], cond)
            if code == 304:
                return []
            if code != 200:
                self.bad(s, code, head)
            raw = helper("parse", body, 60)
            if not raw:
                raise Refused("the feed had no stories")
            s["etag"], s["changed"] = (head.get(k, "")[:200] for k in ("etag", "last-modified"))
            return [x for x in (story(r, name, about, now) for r in raw) if x]
        return work

    def web(self, now):
        """Headlines worldwide that name something on the watchlist. The other headlines are dropped at once."""
        quick = re.compile("|".join(re.escape(norm(a)) for x in self.items for a in x["strong"] + x.get("weak", [])) or r"(?!)")

        def work(s):
            out, end = [], int(now // 60) - 5
            for m in range(max(s.get("minute", 0) + 1, end - 60), end + 1):
                if stopped.is_set():
                    break
                code, head, body = fetch(self.http, time.strftime(WEB_URL, time.gmtime(m * 60)), ["data.gdeltproject.org"], cap=10_000_000)
                if code not in (200, 404):  # 404: no file for that minute
                    self.bad(s, code, head)
                if code == 200:
                    text = zlib.decompressobj(31).decompress(body, 60_000_000).decode(errors="replace")
                    for x in text.splitlines():
                        try:
                            r = json.loads(x)
                        except ValueError:
                            continue
                        if isinstance(r, dict) and r.get("lang") == "en" and not JUNK.match(str(r.get("title"))) and quick.search(norm(html.unescape(str(r.get("title") or ""))[:400])):
                            a = story(dict(title=r["title"], link=r.get("url"), date=str(r.get("date") or "")), WEB, "web", now)
                            if a and not stale(a["title"], a["url"], now) and match(self.items, a["title"])[0]:
                                out.append(a)
                s["minute"] = m
                time.sleep(.3)
            return out
        return work

    def cycle(self, force=False):
        now = time.time()
        self.names(now)
        self.items, self.left = build(now, self.shared, self.college)
        by, new = {x["name"]: x for x in self.items}, []
        for name, about, url, every in SOURCES + [(WEB, "web", "", 300)]:
            if stopped.is_set():
                break
            now = time.time()
            for a in self.guarded(name, every, now, force, self.web(now) if about == "web" else self.feed(name, about, url, now)):
                if a["id"] in self.ids:
                    continue
                self.ids.add(a["id"])
                a["live"] = self.state[name]["gap"] <= 1200  # otherwise we only know it was out some time before now
                a["items"], a["titled"] = match(self.items, a["title"], a["summary"], a["about"])
                a["kind"] = kind_of(a, self.items)
                a["event"] = event(a["title"]) if a["kind"] == "sports" else None
                twin = next((b for b in self.stories + new if not b.get("same") and abs(b["ts"] - a["ts"]) < 2 * DAY and same_story(a, b)), None)
                if twin:
                    a["same"] = twin["id"]
                elif a["live"] and a["items"]:
                    its = [by[n] for n in a["items"]]
                    a["coins"] = [i["coin"] for i in its if i.get("coin")]
                    a["tickers"] = list(dict.fromkeys(t for i in its for t in linked(i["markets"])))[:12]
                    if a["tickers"] or a["coins"]:
                        self.prices.add(a["id"], a["seen"], a["tickers"], a["coins"])
                        self.logged, self.since = self.logged + 1, self.since or a["seen"]
                new.append(a)
        self.score(new)
        append(STORIES, new)
        self.stories = [a for a in self.stories + new if a["ts"] > now - KEEP]
        save(HTTP, self.state)
        self.publish()
        return new

    def score(self, new):
        want = lambda a: a["kind"] == "finance" and a["score"] is None and not a.get("same")
        fresh, late = [a for a in new if want(a)], [a for a in self.stories if want(a)]
        if not fresh and not late:
            return
        try:
            for a, s in zip(fresh + late, finbert([a["title"] for a in fresh + late])):
                a["score"] = s
            append(STORIES, [dict(id=a["id"], rescore=a["score"], at=time.time()) for a in late])
            self.scorer = ""
        except (Refused, OSError, ValueError, subprocess.SubprocessError) as e:
            if not self.scorer:
                print(time.strftime("%F %T"), "scoring", type(e).__name__, str(e)[:300], flush=True)
            self.scorer = str(e)[:150]

    def publish(self):
        now, st = time.time(), self.state
        src = [dict(name=n, ok="ok" in st.get(n, {}) and not st[n].get("fails"), ts=st.get(n, {}).get("ok")) for n in [x[0] for x in SOURCES] + [WEB]]
        bad = [x["name"] for x in src if not x["ok"]]
        notes = [f"Not answering: {', '.join(bad)}." if bad else "", f"Crypto sentiment is off: {self.scorer}." if self.scorer else "", self.left]
        test = dict(logged=self.logged, since=self.since, text="Collecting stories and the Kalshi prices around them. Not judged until 150 games have a clear injury or suspension "
                    "story seen live. Until then nothing here says a price is wrong.")
        save(VIEW, view(self.stories, self.items, now, src, notes, test))


def full():
    return sum(f.stat().st_size for f in DIR.glob("*.json*")) > MAX_LOGS or shutil.disk_usage(DATA).free < MIN_FREE


def run(once=False):
    if not pid.claim(PID, "news"):
        sys.exit("The news reader is already running.")
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: stopped.set())
    r = Reader()
    if once:
        new = r.cycle(force=True)
        try:
            r.prices.step(time.time())
        except Exception as e:
            r.prices.fail(e)
        v = load(VIEW, {})
        print(json.dumps(dict(new=len(new), headline=v.get("headline"), sources={x["name"]: x["ok"] for x in v.get("sources", [])}), indent=1))
        return
    r.prices.start()
    last, seen, why = 0, None, "stopped"
    while not stopped.is_set():
        mark = WATCH.stat().st_mtime_ns if WATCH.exists() else 0
        try:
            if time.time() - last >= 300:
                last = time.time()
                r.cycle()
            elif mark != seen:  # show a change to the watchlist at once
                r.items, r.left = build(time.time(), r.shared, r.college)
                r.publish()
        except Exception as e:  # keep going, but show it
            print(time.strftime("%F %T"), "cycle", type(e).__name__, str(e)[:200], flush=True)
        seen = mark
        if full():
            why = "stopped: disk limit"
            stopped.set()
        stopped.wait(5)
    r.prices.wake.set()
    r.prices.join(15)
    print(time.strftime("%F %T"), why, flush=True)


if __name__ == "__main__":
    a = sys.argv[1] if len(sys.argv) == 2 else ""
    if a == "stop":
        print("stopping" if pid.stop(PID, "news") else "not running")
    elif a in ("parse", "score"):
        {"parse": parse_worker, "score": score_worker}[a]()
    elif a == "setup":
        setup()
    elif a in ("run", "once"):
        try:
            run(a == "once")
        finally:
            pid.release(PID)  # only removes our own
    else:
        sys.exit(__doc__)
