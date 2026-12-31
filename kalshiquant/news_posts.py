"""Public posts from a fixed list of newsrooms, agencies and reporters on Bluesky, plus the Hacker News front page.
read(state, now, http) returns rows that news.story() takes. It starts no process and never raises.

Only public, no-login read APIs are used, and only text, link and time are kept. Terms and the account list are in docs/experiments/news_posts.md.
Post text is untrusted data: it is cleaned, stored and matched, and nothing in it is followed."""
import json, re, time
from datetime import datetime, timezone
from . import news

ACCOUNTS = [
    ('apnews.com', 'politics', 'wire newsroom, own domain'),
    ('reuters.com', 'politics', 'wire newsroom, own domain'),
    ('npr.org', 'politics', 'public radio newsroom, own domain'),
    ('nytimes.com', 'politics', 'newspaper, own domain'),
    ('washingtonpost.com', 'politics', 'newspaper, own domain'),
    ('theguardian.com', 'politics', 'newspaper, own domain'),
    ('axios.com', 'politics', 'newsroom, own domain'),
    ('politico.com', 'politics', 'politics newsroom, own domain'),
    ('thehill.com', 'politics', 'politics newsroom, own domain'),
    ('cbsnews.com', 'politics', 'broadcast newsroom, own domain'),
    ('nbcnews.com', 'politics', 'broadcast newsroom, own domain'),
    ('pbsnews.org', 'politics', 'public broadcaster, own domain'),
    ('semafor.com', 'politics', 'newsroom, own domain'),
    ('latimes.com', 'politics', 'newspaper, own domain'),
    ('propublica.org', 'politics', 'non-profit investigative newsroom, own domain'),
    ('votebeat.org', 'politics', 'election administration newsroom, own domain'),
    ('ballotpedia.org', 'politics', 'election reference publisher, own domain'),
    ('cookpolitical.com', 'politics', 'election ratings publisher, own domain'),
    ('scotusblog.com', 'politics', 'Supreme Court newsroom, own domain'),
    ('electionmaps.uk', 'politics', 'UK election data publisher, own domain'),
    ('gelliottmorris.com', 'politics', 'data journalist on polling, own domain, verified by Bluesky'),
    ('taniel.bsky.social', 'politics', 'election results reporter, verified by Bluesky'),
    ('aedwardslevy.bsky.social', 'politics', 'polling editor, verified by CNN'),
    ('kyledcheney.bsky.social', 'politics', 'Politico legal reporter, verified by Bluesky'),
    ('sahilkapur.bsky.social', 'politics', 'NBC News politics reporter, verified by NBC News'),
    ('espn.com', 'sports', 'sports newsroom, own domain'),
    ('theathletic.com', 'sports', 'sports newsroom, own domain'),
    ('theathleticfc.bsky.social', 'sports', 'The Athletic soccer desk, verified by Bluesky'),
    ('nba.com', 'sports', 'the league itself, own domain'),
    ('defector.com', 'sports', 'sports newsroom, own domain'),
    ('brucefeldmancfb.bsky.social', 'sports', 'college football reporter, verified by The Athletic'),
    ('sandonfl.bsky.social', 'sports', 'NFL reporter, verified by The Athletic'),
    ('nbasarah.bsky.social', 'sports', 'NBA reporter, verified by Bluesky'),
    ('awfulannouncing.bsky.social', 'sports', 'sports media newsroom, verified by Bluesky'),
    ('federalreserve.gov', 'economics', 'Board of Governors, government domain'),
    ('newyorkfed.org', 'economics', 'Federal Reserve Bank of New York, own domain'),
    ('marketplace.org', 'economics', 'public radio economics newsroom, own domain'),
    ('nber.org', 'economics', 'research body that dates recessions, own domain'),
    ('piie.com', 'economics', 'economics research institute, own domain'),
    ('economist.com', 'economics', 'newsroom, own domain'),
    ('calculatedrisk.bsky.social', 'economics', 'long-running economic data blog, verified by Bluesky'),
    ('jeffstein.bsky.social', 'economics', 'Washington Post economics reporter, verified by the Post'),
    ('nws.noaa.gov', 'weather', 'US National Weather Service, government domain'),
    ('ecmwf.int', 'weather', 'European weather forecasting centre, own domain'),
    ('metoffice.gov.uk', 'weather', 'UK Met Office, government domain'),
    ('weathernetwork.bsky.social', 'weather', 'weather broadcaster, verified by Bluesky'),
    ('sonofjud.bsky.social', 'weather', 'weather reporter, verified by The New York Times'),
    ('deadline.com', 'entertainment', 'trade newsroom, own domain'),
    ('thr.com', 'entertainment', 'The Hollywood Reporter, own domain'),
    ('billboard.com', 'entertainment', 'music trade and chart publisher, own domain'),
    ('rollingstone.com', 'entertainment', 'magazine, own domain'),
    ('indiewire.com', 'entertainment', 'film trade newsroom, own domain'),
    ('vulture.com', 'entertainment', 'culture newsroom, own domain'),
    ('ew.com', 'entertainment', 'Entertainment Weekly, own domain'),
    ('techcrunch.com', 'science and technology', 'technology newsroom, own domain'),
    ('theverge.com', 'science and technology', 'technology newsroom, own domain'),
    ('arstechnica.com', 'science and technology', 'technology newsroom, own domain'),
    ('wired.com', 'science and technology', 'magazine, own domain'),
    ('404media.co', 'science and technology', 'technology newsroom, own domain'),
    ('engadget.com', 'science and technology', 'technology newsroom, own domain'),
    ('technologyreview.com', 'science and technology', 'MIT Technology Review, own domain'),
    ('jasonschreier.bsky.social', 'science and technology', 'Bloomberg games reporter, verified by Bluesky'),
    ('nature.com', 'science and technology', 'journal newsroom, own domain'),
    ('science.org', 'science and technology', 'journal newsroom, own domain'),
    ('newscientist.com', 'science and technology', 'magazine, own domain'),
    ('quantamagazine.org', 'science and technology', 'science newsroom, own domain'),
    ('nasaspaceflight.com', 'science and technology', 'spaceflight newsroom, own domain'),
    ('spaceflightnow.com', 'science and technology', 'spaceflight newsroom, own domain'),
    ('bloomberg.com', 'companies', 'business newsroom, own domain'),
    ('wsj.com', 'companies', 'business newspaper, own domain'),
    ('financialtimes.com', 'companies', 'business newspaper, own domain'),
    ('cnbc.com', 'companies', 'business broadcaster, own domain'),
    ('businessinsider.com', 'companies', 'business newsroom, own domain'),
    ('fortune.com', 'companies', 'business magazine, own domain'),
    ('forbes.com', 'companies', 'business magazine, own domain'),
    ('fastcompany.com', 'companies', 'business magazine, own domain'),
    ('theinformation.com', 'companies', 'technology business newsroom, own domain'),
]
# The account behind each handle when the list was reviewed. A handle that moves to another account is not read.
DIDS = {a[0]: "did:plc:" + i for a, i in zip(ACCOUNTS, """
a67zdrt4nl2tv2qojpngogbq jbvnehrrdqoulco4rf5gxg5r ln72v57ivz2g46uqf4xxqiuh eclio37ymobqex2ncko63h4r k5nskatzhyxersjilvtnz4lh
vovinwhtulbsx4mwfw26r5ni f6avy7jkujdhusski5n64joj yf6hctt2ug3qyfty4in64yob longoqrn76dzlzuczatyu6np 3bxtpdpr73tf7tldv5q4oyqc
wmho6q2uiyktkam3jsvrms3s dtwphuxvtvimwtra5yh4ujt4 2jwxoziacifmtqa5felhqms6 d2jith367s6ybc3ldsusgdae k4jt6heuiamymgi46yeuxtpt
zwwgrkndlqqmmb5zz6n4nkwi 45c2evlvvdw3l57gpkrlbh53 s7soaepovbjzupe4qxayfppj wjki6t3z6bafzdk6wackqkdt iozffsic2xf3m263j3l7i5vo
sbdnltkjqzeb5qshxmi7wu2i 7vj2towokzui3hgna5u5u46f prpvntklgieefdnv234z5gae euynv325eix7glyek377orak ihpglfqq3dapqjmwl2ntktil
x7d6j54pm22ufehkes6jo4jf b2kutgxqlltwc6lhs724cfwr fa7xejyd32fvuar5hpa2n2yi 7sfnardo5xxznxc6esxc5ooe n2kurkne2vwpccuqwz37ggdm
56v6wuenflmvpum3plmss6rq gp766jn5sd4fici64ubwtvgj ar64irgfsivc76wkio5oylob f5oj3h5yslnl5ymnvya5aecv d3vmaxc5ytftnf4gwdwptupg
xh3dnes3hzkeq5i5m5issbrm 2576uknww7qjhntzdsvyhbbp v7wvtabl4o6u5f426wqncxcu bypjzsq5xtw26b5ywo6oqhpe mhzk3blh4pfxo3fqh2meowbb
qbtjb26eqbpasxhyoyl2lzh5 wux3xavyu7fw2v64prcz3uuf pfot5zyhod4cxwc5gfhzds4i 4jtxreeqtjxdorgduybe4nkj pzn3wkuiqw224zyfwvdhpn6j
ijowi267hvsjdycy6xvdj63b lkdv6poichjdskci2flktdsr sanfemo6qfnbaxdoi2q2vnvl 5ldkg26osbcsbbktk4n6kfr3 sobuuoeq2fx72o26vpoclgki
vf32tdeunh3ra6nvclxhmeuo vvclu5gn722rmop3be267ncq sfvkd7mmhdpilq6zwiomisqe inf7mzxur3tdo4m425qnumra vtpyqvwce4x6gpa5dcizqecy
7exlcsle4mjfhu3wnhcgizz6 wld6fad6xsm4tz4kfkoikun2 inz4fkbbp7ms3ixufw6xuvdi vcepp6trx4vpe5ourxso4tjl hpnjvcdy2eb4f7wmrdfuka3h
n6ntylxdpoo74zfscij4zpwr 2mkgbhbhqvappkkorf2bzyrp vrsppvjc5fysqnm2zshiirey vqgovau5gkirnk3ss5qwjdmz 546qgaw5whiyfktyiyzv4z3p
vfktz6qe6vy7serr3wqutpzt yifpqamzwvp3g4szr44mz37r cbjn5rfoo4owohtvovqdqoss uewxgchsjy4kmtu7dcxa77us i3fhjvvkbmirhyu4aeihhrnv
5u54z2qgkq43dh2nzwzdbbhb m7ks2xhfuku7errrtfjux2lg azsiq6a5plbpa7ekw7pdrnum cl7awuutp2yyt7umofer4djk 2w45zyhuklwihpdc7oj3mi63
rekelktn5jkrlzdnkc5376ot 2zrav4rcsqjxswz6yxo45uiw
""".split())}

BSKY = "public.api.bsky.app"
HN = "hacker-news.firebaseio.com"
EVERY = 300  # seconds before one account, or Hacker News, is asked again
BUDGET = 60  # seconds one call may take; accounts not reached go first next time
PAUSE = .1  # between requests
FIRST = news.DAY  # how far back the first read of an account goes
PAGE, FRONT = 30, 30  # posts asked per account; Hacker News front page length
CAP = news.MAX_FEED
OUTAGE = 3  # this many connection or server errors in a row stops the read


class Limited(Exception):
    """The whole service asked us to wait."""
    def __init__(self, wait):
        super().__init__(f"asked to wait {int(wait)} s")
        self.wait = wait


class Down(Exception):
    """A connection or server error, as opposed to one bad account."""


def dictionary(d, key):
    if not isinstance(d.get(key), dict):
        d[key] = {}
    return d[key]


def number(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else 0


def limit_wait(head, now):
    """Seconds to stay away, from Retry-After or RateLimit-Reset, between a minute and a day."""
    for name, base in (("retry-after", 0), ("ratelimit-reset", now)):
        v = str(head.get(name) or "")
        if v.isdigit():
            return min(max(int(v) - base, 60), news.DAY)
    return 900


def get(http, host, path, now):
    try:
        code, head, body = news.fetch(http, f"https://{host}{path}", [host], cap=CAP)
    except news.Refused:
        raise
    except Exception as e:
        raise Down(type(e).__name__) from e
    if code in (403, 429):
        raise Limited(limit_wait(head, now) if code == 429 else 3600)
    if code >= 500:
        raise Down(f"HTTP {code}")
    if code != 200:
        raise news.Refused(f"HTTP {code}")
    return json.loads(body)


def post_row(item, handle, about):
    """(indexed time, time, row) for one of the account's own posts, or None for reposts, pins, replies and anything unexpected."""
    try:
        if "reason" in item:
            return None
        post = item["post"]
        record, author = post["record"], post["author"]
        if record.get("reply") or author["did"] != DIDS[handle]:
            return None
        key = post["uri"].rsplit("/", 1)[1]
        if not re.fullmatch(r"[A-Za-z0-9]{1,64}", key):
            return None
        indexed = news.when(post["indexedAt"])
        if indexed is None:
            return None
        ts = min(news.when(record.get("createdAt")) or indexed, indexed)  # createdAt is whatever the author's app sent
        embed = post.get("embed") or {}
        card = news.clean((embed.get("external") or {}).get("title"), 300)  # the headline of a linked article
        text = news.clean(record.get("text"), 300)
        title = news.clean(text or card, 200)
        if not title:
            return None
        summary = card if card and card != title else text if text != title else ""
        return indexed, ts, dict(title=title, link=f"https://bsky.app/profile/{handle}/post/{key}", summary=summary,
                                 date=datetime.fromtimestamp(ts, timezone.utc).isoformat(), source=f"Bluesky @{handle}", about=about)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError, OverflowError, OSError):
        return None


def account(s, handle, about, now, http):
    data = get(http, BSKY, f"/xrpc/app.bsky.feed.getAuthorFeed?actor={DIDS[handle]}&filter=posts_no_replies&limit={PAGE}", now)
    feed = data["feed"]
    if not isinstance(feed, list):
        raise ValueError("no feed")
    last = number(s.get("last")) or now - FIRST
    rows = [r for r in (post_row(x, handle, about) for x in feed) if r]
    new = [r for r in rows if r[0] > last]
    s["last"] = max([last] + [min(r[0], now) for r in new])
    return [r[2] for r in sorted(new, key=lambda r: r[0])]


def bluesky(state, now, http, out, end):
    if now < number(state.get("wait")):
        return
    accounts = dictionary(state, "accounts")
    due = []
    for handle, about, _ in ACCOUNTS:
        s = dictionary(accounts, handle)
        if now >= number(s.get("next")):
            due.append((number(s.get("tried")), handle, about, s))
    down = 0
    for _, handle, about, s in sorted(due, key=lambda d: d[0]):  # longest unread first
        if time.monotonic() > end or down >= OUTAGE:
            break
        s["tried"] = now
        try:
            out.extend(account(s, handle, about, now, http))
            s["next"], down = now + EVERY - 10, 0
            s.pop("fails", None)
            s.pop("error", None)
        except Limited as e:
            state["wait"], state["error"] = now + e.wait, str(e)
            return
        except Exception as e:
            s["fails"] = int(number(s.get("fails"))) + 1
            s["next"] = now + min(EVERY * 2 ** min(s["fails"], 10), news.DAY)
            s["error"] = f"{type(e).__name__}: {str(e)[:120]}"
            down = down + 1 if isinstance(e, Down) else 0
        time.sleep(PAUSE)
    if down >= OUTAGE:
        state["wait"], state["error"] = now + EVERY, "several requests in a row failed"
    else:
        state.pop("error", None)


def hacker_news(state, now, http, out, end):
    """New arrivals on the front page: headline, discussion link and submission time. No user names are kept."""
    s = dictionary(state, "hn")
    if now < number(s.get("next")):
        return
    try:
        top = [i for i in get(http, HN, "/v0/topstories.json", now)[:FRONT] if type(i) is int]
        seen = [i for i in s.get("seen") or [] if type(i) is int] if isinstance(s.get("seen"), list) else []
        have, failed = set(seen), 0
        for i in top:
            if i in have:
                continue
            if time.monotonic() > end or failed >= OUTAGE:
                break
            try:
                item = get(http, HN, f"/v0/item/{i}.json", now)
                seen.append(i)
                if isinstance(item, dict) and item.get("type") == "story" and not item.get("dead") and not item.get("deleted"):
                    title, ts = news.clean(item.get("title"), 200), min(number(item.get("time")), now)
                    if title and ts > 0:
                        out.append(dict(title=title, link=f"https://news.ycombinator.com/item?id={i}", summary="", date=datetime.fromtimestamp(ts, timezone.utc).isoformat(),
                                        source="Hacker News", about="science and technology"))
                failed = 0
            except Limited:
                raise
            except Exception:
                failed += 1
            time.sleep(PAUSE)
        s["seen"], s["next"] = seen[-500:], now + EVERY - 10
        s.pop("fails", None)
        s.pop("error", None)
    except Exception as e:
        s["fails"] = int(number(s.get("fails"))) + 1
        s["next"] = now + max(min(EVERY * 2 ** min(s["fails"], 10), 7200), getattr(e, "wait", 0))
        s["error"] = f"{type(e).__name__}: {str(e)[:120]}"


def read(state, now, http):
    """New posts since the last call, as dicts with title, link, summary, date, source and about.
    `state` is a plain dict (JSON safe) that is updated in place and saved by the caller. `http` is news.client().
    A first read, or one after a long gap, returns at most the newest PAGE posts of each account."""
    out = []
    for source in (hacker_news, bluesky):
        try:
            source(state, now, http, out, time.monotonic() + BUDGET * (.25 if source is hacker_news else .75))
        except Exception as e:  # a broken state file or a surprise must never stop the caller
            try:
                state["error"] = f"{type(e).__name__}: {str(e)[:120]}"
            except Exception:
                pass
    return out
