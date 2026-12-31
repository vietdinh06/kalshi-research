"""Headlines, articles and posts matched to every kind of open Kalshi market, with the prices around them. A hypothesis under test, never advice.
python -m kalshiquant.news_wide once   read every source now and write data/state/news_wide.json
python -m kalshiquant.news_wide run    keep doing that every 5 minutes
python -m kalshiquant.news_wide stop   ask a running copy to finish and exit
python -m kalshiquant.news_wide judge  score the test, once, and only when the plan allows it; later runs show that same result

Separate from kalshiquant.news, whose own test is frozen: nothing here writes to its files. No forecast, verdict or play-money desk may
read this until the test in docs/experiments/news_wide.md passes. Text from the web is untrusted and is only compared with market names."""
import hashlib, json, math, random, re, shutil, signal, sys, threading, time, zlib
from collections import Counter, defaultdict
from . import markets, news, pid
from .config import DATA, ROOT, STATE
from .fees import fee

DIR, VIEW, PID = DATA / "news_wide", STATE / "news_wide.json", STATE / "news_wide.pid"
STORIES, QUOTES, SOURCE_STATE = DIR / "stories.jsonl", DIR / "quotes.jsonl", DIR / "sources.json"
RESULT = ROOT / "reports" / "news_wide.json"  # written once
CODE = hashlib.sha256(b"".join(f.read_bytes() if f.exists() else b"-" for f in (ROOT / "kalshiquant" / f"{n}.py" for n in ("news_wide", "news", "news_posts", "news_sources", "markets", "fees")))).hexdigest()[:12]
# CODE is kept with every story, so that a rule change during the test shows
AFTER = (0, 5, 15, 60, 1440)  # minutes after a story is first seen
BEFORE = -60  # and the price an hour earlier, from Kalshi's one-minute candles
RATE = .3  # Kalshi requests a second, everything included
MAX_LOGS, MIN_FREE, KEEP = 500e6, 20e9, 3 * 86400
MIN_VOLUME = 20  # contracts traded in the event in the last day; below that a price log says nothing
LATE, LAST_LATE, GIVE_UP = 180, 900, 14 * 86400  # seconds after which a quote is marked late, and when a missing exit is no longer looked for
PER_STORY, PER_CYCLE = 3, 60  # events linked to one story, and stories priced in one round
stopped = threading.Event()

# ---------- which headline belongs to which event ----------
# Markets on a number (a price, an index, a count) have no name to look for, so their usual wording in the news is written down here.
MOVE = r"\b(?:falls?|fell|rises?|rose|jumps?|jumped|slips?|slipped|settles?|surges?|surged|drops?|dropped|climbs?|climbed|gains?|steady|eases?|hits?|retreats?|tumbles?|slides?|sinks?|soars?|rall(?:y|ies)|plunges?|dips?|edges?|record|crash(?:es)?)\b"
ABROAD = r"(?!.*(?:\bRs\b|₹|\brupee|\blakh|\btola\b|\b2[24][Kk]\b|\bcarat\b|\bkarat\b|\bIndia|\bDelhi\b|\bMumbai\b|\bDubai\b|\bUAE\b|\bPakistan|\bPhilippine|\bSri Lanka|\bVietnam|\bEgypt|\bmedal|\bjewel|₱|\btael\b|\bJD ?\d|\bper gram\b|\blocal market))"
COIN = r"(?! Cash| SV| Classic| ATM| Depot| Magazine)(?!.*(?:\bcovered call|\bdistribution|\bdividend|\bpayout|\bATMs?\b|\bdifficulty|\bhash ?rate))(?=.*(?:\bprices?\b|\bETFs? (?:in|out)flows?|\$\d[\d,]{3,}|\$\d+[kK]\b|" + MOVE + "))"
CURATED = [(re.compile(a), re.compile(b)) for a, b in [
    (r"KXFED(DECISION|HIKE|CUT)?$|KXRATECUT\w*", r"\b(?:Fed|FOMC|Federal Reserve)\b(?=.*\b(?:rates?|cuts?|hikes?|minutes|meeting|holds?|pauses?|policy)\b)|\brates? (?:cuts?|hikes?|rises?)\b(?=.*\b(?:Fed|Federal Reserve)\b)"),
    (r"KX(CPI|CPIYOY|CPICORE|CPICOREYOY|PCECORE|PCE|LCPIMAXYOY)$", r"\b(?:U\.?S\.?|America|American|Fed) (?:\w+ ){0,2}(?:inflation|CPI|consumer prices)\b|^(?=.*\b(?:CPI|PCE) (?:report|data|index)\b)(?!.*\b(?:China|India|Japan|Australia|UK|euro|Tokyo|Canada|Turkey|Nigeria)\b)"),
    (r"KX(PAYROLLS|U3|UNEMPLOYMENT|JOBLESS)\w*$", r"\b(?:U\.?S\.?|America(?:n|'s)?) (?:\w+ ){0,2}(?:unemployment|jobless|payrolls|jobs report|job (?:growth|gains|losses))\b|\bnonfarm payrolls\b"),
    (r"KXGDP$|KXGDPYEAR$", r"\bU\.?S\.? (?:\w+ ){0,2}(?:economy|GDP|economic growth)\b(?=.*\b(?:grew|grows|growth|GDP|shrank|expands?|contracts?)\b)"),
    (r"KXAAAGAS(?:[DWM]|MAX\w*|MIN\w*)$", r"\b(?:U\.?S\.?|[Nn]ational|[Nn]ationwide|AAA|America)\b(?!.*\b(?:[Nn]atural|petrochemical)).*\b[Gg]as(?:oline)? prices?\b|\b[Gg]as(?:oline)? prices?\b.*\b(?:national average|nationwide|AAA)\b"),
    (r"KXDIESEL[DWM]\w*$", r"\b(?:U\.?S\.?|[Nn]ational|[Nn]ationwide|AAA|EIA)\b.*\b[Dd]iesel (?:fuel )?prices?\b|\b[Dd]iesel (?:fuel )?prices?\b.*\b(?:national average|nationwide|AAA|EIA)\b"),
    (r"KXWTI\w*|KXOIL\w*", r"\b(?:[Oo]il|[Cc]rude|WTI)(?: [Oo]il)? (?:(?:[Pp]rices?|[Ff]utures|[Bb]enchmarks)\b|(?:" + MOVE + "))(?!.*\\b(?:palm|olive|edible|cooking|soybean|coconut) oil)"),
    (r"KXBRENT\w*", r"\bBrent\b(?=.*(?:\b(?:crude|oil|futures|barrel)\b|\$\d))|\b(?:[Oo]il|[Cc]rude)\b.*\bBrent\b"),
    (r"KXNATGAS\w*", r"\b(?:U\.?S\.?|Henry Hub|Nymex|NYMEX)\b.*\b[Nn]atural [Gg]as (?:[Pp]rices?|[Ff]utures)\b|\b[Nn]at(?:ural )?[Gg]as [Ff]utures\b"),
    (r"KXGOLD(?!SILVER)\w*", r"\b[Gg]old(?:,? (?:and )?[Ss]ilver)? (?:(?:[Pp]rices?|[Ff]utures)\b|(?:" + MOVE + "))" + ABROAD),
    (r"KXSILVER\w*", r"\b[Ss]ilver (?:(?:[Pp]rices?|[Ff]utures)\b|(?:" + MOVE + "))" + ABROAD),
    (r"KXINX(?!VSGOLD)\w*", r"\bS&P 500\b(?=.*" + MOVE + r")|\bWall (?:Street|St)\b(?=.*\b(?:closes?|ends?|closed|ended|opens?|lower|higher|stocks|" + MOVE[5:] + ")"),
    (r"KXNASDAQ\w*", r"\bNasdaq\b(?!\s*[:)-])(?!.*\b(?:holiday|trading hours|listing|delist|open or closed|[Nn]otice|compliance)\b)(?=.*(?:\b(?:lower|higher|stocks)\b|" + MOVE + "))"),
    (r"KXTNOTE\w*|KX10Y\w*", r"\b(?:10-year|Treasury) yields?\b"),
    (r"KXMORTGAGE\w*|KX30YMORT\w*|KXFRM\w*", r"\b[Mm]ortgage rates?\b(?!.*\b(?:UK|Canada|Canadian|Australia|New Zealand|Ireland)\b)"),
    (r"KXBTC(?!15M|401K)\w*", r"\b(?:Bitcoin|BTC)\b" + COIN),
    (r"KXETH(?!15M)\w*", r"\b(?:Ethereum|Ether|ETH)\b" + COIN),
    (r"KXGOVSHUT\w*|KXGOVTSHUT\w*|KXSHUTDOWN\w*", r"^(?!.*\b(?:Chicago|[Cc]ity|[Cc]ounty|[Ss]tate)\b).*\b[Gg]overnment [Ss]hutdown\b"),
    (r"KXHORMUZ\w*", r"\bHormuz\b"),
    (r"KXMEASLES\w*|KXAVGMEASLES\w*", r"\b[Mm]easles\b(?=.*\b(?:U\.?S\.?|cases?|outbreaks?|CDC|deaths?|dies)\b)(?!.*\b(?:Bangladesh|UK|England|Canada|Mexico|Nigeria|Pakistan|India|Ontario|Alberta|Australia|NSW|Africa|Europe|Switzerland|Swiss|Germany|France|Karachi|Sindh|Punjab|Lahore|Kabul|Zealand|Vietnam|Philippines|Indonesia|Samoa|Dhaka|Scotland|Ireland|London)\b)"),
    (r"KXTORNADO\w*", r"\b[Tt]ornado(?:es)?\b(?=.*\b(?:confirmed|NWS|National Weather Service|touch(?:es|ed) down|outbreak|warning|watch)\b)"),
    (r"KXSPACEXCOUNT\w*", r"\b(?:SpaceX|Falcon 9)\b(?=.*\b(?:launch(?:es|ed)?|liftoff|rocket|scrubs?)\b)"),
    (r"KXSTARSHIP\w*", r"\bStarship\b(?=.*\b(?:SpaceX|launch|flight|test|orbit)\b)"),
    (r"KXGTA\w*UNITS\w*", r"\b(?:GTA (?:6|VI)|Grand Theft Auto (?:6|VI))\b(?=.*\b(?:sold|sales|sells?|copies|units|revenue|billion|million)\b)"),
    (r"KXGTA(?!\w*UNITS)\w*", r"\b(?:GTA (?:6|VI)|Grand Theft Auto (?:6|VI))\b(?=.*\b(?:releas\w*|delay\w*|launch\w*|price)\b)"),
    (r"KXTRUMPAPPROV\w*|KXAPRPOTUS\w*|KXTRUMPVH\w*", r"\bTrump\b.*\bapproval (?:rating|poll|number)|\bapproval (?:rating|poll|number).*\bTrump\b"),
]]

# For the rest: when an event's title says the first, a headline must say the second.
TOPICS = [(re.compile(a, re.I), re.compile(b, re.I)) for a, b in [
    (r"\b2028 (?:Democratic|Republican)|\bpresidential\b.*\b(?:nominee|primary|winner|election|caucus)|\bpresidential run\b|\brun for president|\bpresident in 2028|\bannounce a presidential", r"\b2028\b(?!.*(?:\bolympic|\bLA28\b|\brecruit|\bclass\b|\bcommit|\bdraft\b|\beuro\b|\bworld cup))|\bpresidential (?:run|bid|campaign|candidate|primary|race|hopeful|contender|ambitions|nominee)|\bWhite House (?:run|bid)|\brun(?:ning)? for president"),
    (r"\bnominee|\bprimary\b", r"\bprimar(?:y|ies)\b(?! (?:care|school|market|cause|source|reason|suspect|goal))|\bnominee|\bnomination|\bcampaign|\bcandidate|\bre-?election|\brun(?:s|ning)? for\b"),
    (r"\bgovernor|\bmayor", r"\bgubernatorial|\bgovernor(?:'s|s)? (?:race|election|candidate|bid|run|primary|campaign)|\b(?:run|runs|running|bid|candidates?|campaign) for (?:\w+ )?(?:governor|mayor)|\bmayoral|\bmayor(?:'s)? (?:race|election|candidate|bid)"),
    (r"\bsenate\b.*(?:winner|race|election)|\bhouse\b.*winner", r"\bsenate (?:race|run|bid|seat|campaign|candidate)|\bgovernor(?:'s)? race|\bgubernatorial|\brun(?:s|ning)? for|\bcampaign|\bcandidate|\bre-?election|\bpoll\b|\bmayoral|\belection"),
    (r"\bimpeach", r"\bimpeach"),
    (r"\bleave|\bout as\b|\breplaced\b|\bout\?|\bresign|\bstep down|\bfired\b|\bout in\b|\bout before\b|\bdepart", r"\bresign|\bstep(?:s|ping|ped)? (?:down|aside)|\bfir(?:ed|es|ing)\b(?! (?:on|at|upon|squad|back|off|up|away))|\boust|\bquit(?:s|ting)?\b|\bdepart(?:s|ing|ure|ed)\b|\bleav(?:es|ing) (?:post|role|job|as|the (?:job|post|role|company|administration)|administration|company)|\bto leave\b|\breplace[ds]?\b|\bsuccessor|\bretir(?:e|es|ing|ement)\b|\bremoved as\b|\bstay(?:s|ing)? on\b"),
    (r"\bretire[sd]?\b", r"\bretir|\bre-?election|\bstep(?:s|ping)? down|\brun again"),
    (r"\barrest|\bindict|\bcharged\b|\bcriminal charges?\b|\bjail|\bprison", r"\barrest|\bindict|\bcharged with\b|\bcharges\b|\bcustody|\bsentenced|\bprison|\bjail"),
    (r"\bpardon", r"\bpardon|\bclemency|\bcommut"),
    (r"\bconfirm(?:ed|ation)?\b.*\b(?:senate|as|secretary|chair)\b", r"\bconfirm|\bnominee|\bnomination|\bhearing"),
    (r"\bearnings\b.*\brelease|\brelease\b.*\bearnings", r"\bearnings\b(?=.*\b(?:date|to report|announce|schedul|results|call)\b)(?!.*\b(?:week ahead|stocks? to)\b)|\b(?:fourth|first|second|third)[- ]quarter\b.*\b(?:results|report)|\bto report\b.*\bquarter"),
    (r"\btrade deals?\b|\btrade agreements?\b", r"\btrade (?:deal|agreement|pact|talks|truce|negotiation)"),
    (r"\b(?:gas|gasoline) prices?\b", r"\b(?:gas|gasoline|fuel) (?:prices?|tax(?!.*&))|\bprices? (?:of|for) gas|\bpump prices"),
    (r"\b(?:trips|orders|subscribers|users|bookings|foot traffic|passengers|visitors)\b", r"\b(?:trips|orders|subscribers|users|bookings|foot traffic|passengers|visitors)\b(?=.*\b(?:million|billion|record|percent)\b|.*\d%)|\bquarterly (?:results|earnings)|\bquarter (?:results|earnings)"),
    (r"\bproduction\b", r"\bproduction|\boutput|\bproduc(?:es|ed|ing)\b|\bbuil(?:ds|t)\b"),
    (r"\bimports?\b", r"\bimports\b|\btrade deficit"),
    (r"\brate decision", r"\binterest rates?|\brate (?:cut|hike|decision|rise)|\b(?:cuts?|holds?|raises?|hikes?) (?:key |policy |benchmark )?rates?\b|\bmonetary policy"),
    (r"\boscar|\bacademy award", r"\boscars?\b|\bacademy awards?"),
    (r"\bgrammy", r"\bgrammys?\b"), (r"\bemmy", r"\bemmys?\b"), (r"\bgolden globe", r"\bgolden globes?\b"), (r"\bbafta", r"\bbaftas?\b"),
    (r"\bcritics choice", r"\bcritics'? choice"), (r"\bSAG\b|\bactor awards", r"\bSAG\b|\bactor awards"), (r"\bcannes", r"\bcannes"),
    (r"\brotten tomatoes", r"\brotten tomatoes|\breview"), (r"\bbox office|\bopening weekend", r"\bbox office|\bopening weekend"),
    (r"\bnext james bond|\bcast\b|\bplay(?:ed)?\b.*\bmovie", r"\bcast(?:s|ing)?\b|\bto play\b|\bjoins\b|\bbond\b"),
    (r"\bsuper bowl", r"\bsuper bowl"), (r"\bworld series", r"\bworld series"), (r"\bstanley cup", r"\bstanley cup"), (r"\bmvp\b", r"\bmvp\b"), (r"\bheisman", r"\bheisman"),
    (r"\bhall of fame", r"\bhall of fame"), (r"\bnext team\b|\bplayers? traded\b|\bbe traded\b|\bsign with", r"\btrade|\bsign(?:s|ed|ing)?\b|\bfree agen|\bcontract\b|\bjoins?\b"),
    (r"\bceasefire|\bpeace|\bend the war", r"\bceasefire|\btruce|\bpeace (?:deal|talks|plan|agreement)"),
    (r"\bacquire|\bmerger|\bbuy\b|\btakeover", r"\bacqui|\bmerge|\btakeover|\bbuyout|\bto buy\b|\bbid for\b"),
    (r"\bIPO\b|\bgo public|\bpublicly list", r"\bIPO\b|\bgo(?:es|ing)? public|\bpublic offering|\bfil(?:es|ed) (?:confidentially )?to list"),
    (r"\bof the year\b", r"\bof the year\b"),
    (r"\bnext CEO\b|\bnew CEO\b", r"\b(?:named|names|appoint(?:s|ed)|tapped|taps|succeeds?|successor|next|new|incoming)\b.*\bCEO\b|\bCEO\b.*\b(?:successor|step(?:s|ping)? down|to become)\b"),
    (r"\bCEO\b", r"\bCEO\b|\bchief executive"),
    (r"\bbest ai\b|\btop ai\b", r"\b(?:AI|model|chatbot|arena|benchmark|leaderboard)\b"),
    (r"\blaunch", r"\blaunch|\bliftoff|\bscrub|\blift(?:s|ed)? off"),
    (r"\btariff", r"\btariff"), (r"\bsupreme court|\bSCOTUS", r"\bsupreme court|\bSCOTUS|\bjustices\b"),
    (r"#1 song|\bhot 100\b|\bbillboard", r"^(?!.*(?:\bglobal\b|\brock chart|\bcountry chart|\bU\.?K\.?\b))(?=.*(?:\bhot 100\b|\bbillboard))(?=.*(?:\bno\. ?1\b|#1\b|\bnumber one\b|\btops?\b|\bdebuts?\b))"),
    (r"\balbum", r"\bnew album\b|\balbum\b.*\b(?:release|drops?|out|announce\w*|date|due|tracklist)\b|\b(?:releases?|announces?|drops?)\b.*\balbum\b"),
    (r"\bsong|\bspotify", r"\bnew (?:song|single|track|music)\b|\b(?:releases?|drops?)\b.*\b(?:song|single)\b|\bspotify"),
    (r"\bmarri|\bengaged|\bwedding|\bdivorce|\bpregnan|\bbaby", r"\bmarr(?:y|ies|ied|iage)|\bengage(?:d|ment)|\bwedding|\bdivorce|\bpregnan|\bbaby|\bsplit\b"),
]]
SKIP = re.compile(r"MENTION|KXMVE|15M|5M$|KX(?:HIGH|LOW)|KXTEMP|KXRAIN|KXSNOW|KX(?:NYE)?PRECIP|KX\w*DATACENTER|KXTRUTHSOCIAL|KXTWEET|KX(?:NFL|NBA|NHL|NCAAMB|NCAAWB)(?!.*(?:MVP|COACH|CHAMP|DRAFT|TRADE|TEAM))")  # leagues kalshiquant.news follows, weather that only a forecast moves, and counts no headline speaks to
DATES = re.compile(r"\b(?:(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?(?: \d{1,2}(?:st|nd|rd|th)?)?,?(?: 20\d\d)?|20\d\d(?:-\d\d)?|Q[1-4]|H[12]|FY\d*|[Ww]eek \d+)\b")
NUMBERY = re.compile(r"^(?:above|below|at least|at most|before|after|by|over|under|between|exactly|in|on|week|yes|no|none|other|any|tie|increase|decrease|large|small|minimal|more|less|fewer|no one|nobody|the field|another|field|\W|\d)", re.I)
FIRST = set("Who Will What When How Which Where Does Do Is Are Did Can Has Next Best Top Number Highest Lowest Largest First Last New Total Annual Any Winner Most Least All Average Another Another".split())
LOOSE = {"U.S.", "US", "USA", "United States", "America", "American", "Democratic", "Republican", "Democrat", "GOP", "President", "House", "Senate", "Congress", "Trump", "White House", "Presidential",
         "Election", "Governor", "State", "The", "Party", "Primary", "Oscar", "Oscars", "Winner", "National", "World", "CEO", "Hall", "Fame", "Supreme Court", "SCOTUS", "GDP", "CPI", "PCE", "AI", "EV", "NATO", "Dow", "Gas", "Gold", "Oil", "Diesel", "Unemployment", "Inflation", "Real", "Social", "Security", "Cabinet", "Secretary", "Film", "Picture"}
STOP = set("who will what when how which where does do is are did can has have be been being next before after during by at end year month week day today tomorrow this the a an of to in on for and or as with from any all "
           "officially official announce announced announces first new best top most many much number total more than least winner win wins over under above below between his her their its it year's new time times "
           "become next become get gets another there according per reported release released say says said company market price value high low hit reach U.S. us united states".split())


MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
STATE_VOTE = re.compile(r"\bpresidential (?:election|race|primary|poll|nominee|candidate|vote)|\belectoral (?:votes?|college)", re.I)
PLACES = set("""Alabama Alaska Arizona Arkansas California Colorado Connecticut Delaware Florida Georgia Hawaii Idaho Illinois Indiana Iowa Kansas Kentucky Louisiana Maine Maryland Massachusetts
Michigan Minnesota Mississippi Missouri Montana Nebraska Nevada Ohio Oklahoma Oregon Pennsylvania Tennessee Texas Utah Vermont Virginia Washington Wisconsin Wyoming Canada Mexico China Japan India
Brazil Russia Ukraine Israel Iran Iraq Syria Turkey Germany France Italy Spain Poland Greenland Denmark Switzerland Taiwan Thailand Vietnam Cuba Venezuela Colombia Argentina Chile Peru Australia Egypt
Lebanon Qatar Pakistan Indonesia Malaysia Philippines Cambodia Nigeria Kenya Hungary Romania Greece Ireland Norway Sweden Finland Netherlands Belgium Austria Portugal""".split()) | {
    "New York", "New Jersey", "New Mexico", "New Hampshire", "North Carolina", "South Carolina", "North Dakota", "South Dakota", "Rhode Island", "West Virginia", "South Korea", "North Korea", "Saudi Arabia",
    "United Kingdom", "UK", "European Union", "EU", "South Africa", "New Zealand", "Costa Rica", "El Salvador"}
GAME = re.compile(r"\bvs?\b|\bversus\b|\bclash|\bpreview|\bpredict|\bodds\b|\bbeats?\b|\bwins?\b|\bdraws?\b|\bline-?ups?\b|\bteam news\b|\bface|\bagainst\b|\bhosts?\b|\bbowl\b|\bahead of\b|\bmatch\b", re.I)
OTHER_SPORT = re.compile(r"\bwomen|\bu-?(?:17|18|19|20|21|23)s?\b|\bvolleyball|\bbasketball|\bhoops\b|\bbaseball|\bsoftball|\bwrestling|\bhockey|\brecruit|\btransfer portal|\bto sign\b|\brace to\b", re.I)
ROUNDUP = re.compile(r"\bpredictions? (?:for|include)|\blook(?:ing)? back\b|\byear in review\b|\b(?:biggest|top|most popular|most read) (?:\w+[ -]){0,3}stor(?:y|ies)\b|\bwhat to know today\b|\bnews (?:brief|roundup|today)\b|\bthings to know\b|\bpodcast\b|\b(?:bonus|promo) code|\bopinion\b|\bletters?:", re.I)


def stem(w):
    w = w.lower().replace("'s", "")
    for s in ("ations", "ation", "ements", "ement", "ments", "ment", "ings", "ing", "ions", "ion", "ed", "es", "s", "e"):
        if w.endswith(s) and len(w) - len(s) >= 4:
            return w[:-len(s)]
    return w


def headline(t):
    """A title without the name of the site at its end, whose city or state would otherwise count as a name in the news."""
    t = news.norm(t)
    cut = re.sub(r"\s+(?:[–—|]|-(?= [A-Z]))\s+[^–—|]{2,45}$", "", t)
    return cut if len(cut) >= 30 else t


def old_month(t, now):
    """True when a report is about a month that ended long ago: some sites put today's date on old pages."""
    at = time.gmtime(now).tm_mon
    quarter = re.search(r"\b(?:in|for) (?:the )?(first|second|third|fourth) quarter\b", t, re.I)
    if quarter and ((at - 1) // 3 - "first second third fourth".split().index(quarter[1].lower())) % 4 == 2:
        return True  # two quarters back; the next one can still be a forecast
    return any(3 <= (at - MONTHS.index(m[:3]) - 1) % 12 <= 7 for m in re.findall(r"\b(?:for|in|on) (January|February|March|April|May|June|July|August|September|October|November|December)\b", t))


def stems(t):
    return {stem(w) for w in re.findall(r"[A-Za-z][A-Za-z'-]+", t) if w.lower() not in STOP and len(w) > 2}


def proper(title):
    """Capitalised names in an event title, without question words and dates."""
    t = DATES.sub(" ; ", news.norm(title))
    out = []
    for m in re.finditer(r"[A-Z][\w'&.-]*(?: (?:of|de|la|the|and|&) (?=[A-Z])| [A-Z][\w'&.-]*)*", t):
        w = m[0].rstrip(".'").split()
        while w and (w[0] in FIRST and " ".join(w[:2]) not in PLACES or w[0][0].islower() or (w[0] in ("The", "A", "An") and len(w) == 1)):
            w = w[1:]
        w = re.sub(r"^The (?=U\.?S)|'s$", "", " ".join(w))
        w = "U.S." if w == "U.S" else w
        if len(w) > 1 and w not in out:
            out.append(w)
    return out


def contract_name(n):
    """The name a contract stands for, or None when it is a number, a date or a yes and no."""
    n = re.sub(r"\s*[(:].*$", "", news.norm(n)).strip()
    if NUMBERY.match(n) or not re.match(r"[A-Z]", n) or len(n) < 3 or re.search(r"\b(?:party|parties)$", n, re.I):
        return None
    return n


def rx(names):
    return re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(n) for n in sorted(set(names), key=len, reverse=True)) + r")(?![\w])(?! (?:Valley|County|City|University|College|High|School|Street|Avenue|Airport|Hospital|Island|Beach|Heights|Township)\b)") if names else None


def subject(n, topic):
    """The name comes first and the topic soon after it, or the name is the object of a verb such as fires or indicts."""
    n = re.escape(n)
    return re.compile(rf"(?<![\w-]){n}(?![\w']|, )[^,;:]{{0,50}}?(?:{topic.pattern})|\b(?:ousts?|fires?|fired|replaces?|replacing|succeeds?|arrests?|indicts?) (?:\w+ ){{0,3}}{n}(?![\w'])", re.I)


def compile_event(e):
    """How to recognise a headline about one event, or None when its wording is too ordinary to do that safely."""
    series, title = e.get("series") or "", news.norm(e["title"])
    if SKIP.search(series):
        return None
    for a, b in CURATED:
        if a.match(series):
            return dict(kind="curated", rx=b, rule=a.pattern)
    names = {m["ticker"]: contract_name(m["name"]) for m in e["markets"]}
    listed = len([n for n in names.values() if n]) >= max(2, .6 * len(names))
    anchors = proper(title)
    game = re.fullmatch(r"(.{3,40}?) (?:vs\.?|at) (.{3,40}?)(?:: Winner)?\??", title)
    if game:  # both sides must be named, and only the market on who wins
        if e["category"] != "Sports" or not listed:
            return None
        both = [re.sub(r"\s*\(.*?\)", "", x).replace(" St", " State") if x.endswith(" St") else re.sub(r"\s*\(.*?\)", "", x) for x in game.groups()]
        return dict(kind="game", need=[re.compile("|".join(rf"(?<!\w){re.escape(x)}(?!\w)[^;,]{{0,60}}?(?<!\w){re.escape(y)}(?!\w)" for x, y in (both, both[::-1])))], names={}, topic=GAME, rest=set(), other=OTHER_SPORT, key=both)
    if re.search(r"\bdistrict\b|: ", title) and e["category"] == "Elections" and not listed:
        return None
    topic = next((b for a, b in TOPICS if a.search(title)), None)
    must = [a for a in anchors if a not in LOOSE and not all(w in LOOSE for w in a.split())]
    if listed:
        # one ordinary word, such as Future, Oil or Primetime, is not enough to know a name by
        names = {t: n for t, n in names.items() if n and (" " in n or n in PLACES or re.search(r"[A-Z0-9].*[A-Z0-9]", n))}
        if not names:
            return None
        own = {w for n in names.values() for w in n.split()}
        # words such as "Oscar" are covered by the topic; places and people in the title must be named too
        must = [a for a in must if not (topic and topic.search(a)) and a not in own]
        if not topic:
            return None
        if re.search(r"\bacquired\b", title):  # the headline must say who is being bought, not who is buying
            ns = {t: re.compile(rf"\b(?:acqui(?:re|res|ring|sition of)|to buy|buys|takeover of|bid for|merge[rs]? with) (?:\w+ ){{0,2}}{re.escape(n)}(?=\s*(?:$|[,;:.|-]|(?:for|in|as|amid|at|after|to|deal|over)\b))|(?<![\w-]){re.escape(n)} (?:\w+ ){{0,2}}(?:acquired|takeover|buyout|sale)\b") for t, n in names.items()}
        elif topic.pattern.startswith((r"\bresign", r"\barrest")):  # and here, who is leaving or charged
            ns = {t: subject(n, topic) for t, n in names.items()}
        else:
            ns = {t: rx([n]) for t, n in names.items()}
        rest = stems(DATES.sub(" ", title)) if sum(n in PLACES for n in names.values()) > .5 * len(names) and not must else set()
        return dict(kind="list", need=[rx([a]) for a in must], names=ns, topic=topic, rest=rest, key=sorted(set(names.values())))
    if not must and topic and "Trump" in anchors:
        must = ["Trump"]  # too common a name alone, but not next to a topic such as impeach
    if not must:
        return None
    said = next((a for a, b in TOPICS if a.search(title)), None)
    rest = stems(" ".join(w for w in re.sub("|".join(re.escape(a) for a in anchors), " ", DATES.sub(" ", said.sub(" ", title) if said else title)).split() if w not in FIRST))
    if not topic and not rest:
        return None
    if topic is TOPICS[0][1] and set(must[0].split()) & PLACES:
        topic = STATE_VOTE
    need = [subject(must[0], topic)] if topic and topic.pattern.startswith((r"\bresign", r"\barrest")) else [rx([a]) for a in must]
    return dict(kind="single", need=need, names={}, topic=topic, rest=rest, key=must[:1])


class Matcher:
    """Finds the events a headline is about. An index on first words keeps thousands of events fast."""
    def __init__(self, events, now):
        self.rows, self.index, self.curated = [], defaultdict(set), defaultdict(list)
        for e in events:
            if e["volume24"] < MIN_VOLUME or not usable(e, now):
                continue
            c = compile_event(e)
            if not c:
                continue
            i = len(self.rows)
            self.rows.append((e, c))
            if c["kind"] == "curated":
                self.curated[c["rule"]].append(i)
            else:
                for k in c["key"]:
                    self.index[re.findall(r"\w+", k)[0]].add(i)

    def find(self, title, now):
        """[(event, ticker of the contract to follow)], busiest first."""
        t = headline(title)
        if ROUNDUP.search(t) or len(t.split()) < 5 or old_month(t, now):
            return []
        hits = [(self.rows[i], None) for ids in self.curated.values() if self.rows[ids[0]][1]["rx"].search(t)
                for i in [max(ids, key=lambda i: (longest(self.rows[i][0]) > now + 25 * 3600, self.rows[i][0]["volume24"]))]]
        own = stems(t)
        for i in {i for w in set(re.findall(r"\w+", t)) for i in self.index.get(w, ())}:
            e, c = self.rows[i]
            if not all(r.search(t) for r in c["need"]) or (c["topic"] and not c["topic"].search(t)):
                continue
            named = [k for k, r in c["names"].items() if r.search(t)]
            if c["kind"] == "list" and not named:
                continue
            if c["rest"] and len(c["rest"] & own) < math.ceil((.5 if c["topic"] else .6) * len(c["rest"])):
                continue
            if c.get("other") and c["other"].search(t):
                continue
            hits.append((self.rows[i], named))
        out = []
        for (e, c), named in sorted(hits, key=lambda x: -x[0][0]["volume24"]):
            t = pick(e, named, now)
            if t:
                out.append((e, t))
        return out[:PER_STORY]


def closes(m):
    return news.when(m.get("closes")) or 0


def longest(e):
    return max((closes(m) for m in e["markets"]), default=0)


def usable(e, now):
    return longest(e) > now + 5400


def pick(e, named, now):
    """The contract to follow: one the headline names if any, open for another 25 hours if possible, two-sided, then nearest 50 cents."""
    ms = [m for m in e["markets"] if closes(m) > now + 5400 and m.get("bid") and m.get("ask") and 0 < m["bid"] < m["ask"] < 1 and (not named or m["ticker"] in named)]
    return min(ms, key=lambda m: (closes(m) < now + 25 * 3600, abs(m["bid"] + m["ask"] - 1)))["ticker"] if ms else None


# ---------- the test: see docs/experiments/news_wide.md ----------
MOVE_MIN, SPREAD_MAX, SIZE, AGAIN = .03, .05, 100, 7 * 86400
NEED, NEED_SERIES, FEWEST, END = 200, 40, 100, 1814313600  # 2027-06-30 00:00 UTC


def mid(q):
    return (q["bid"] + q["ask"]) / 2 if q and q.get("bid") and q.get("ask") and 0 < q["bid"] < q["ask"] < 1 else None


def decide(story, quotes, at):
    """The trade the rule makes at time `at`, or None. Only quotes taken by then are looked at."""
    if not story.get("live") or story.get("same") or not story.get("links") or story["seen"] > at:
        return None
    link = story["links"][0]
    q = {}
    for x in quotes:
        if x["id"] == story["id"] and x["ticker"] == link["ticker"] and x["ts"] <= at and not (x["after"] > 0 and x.get("late")):
            q.setdefault(x["after"], x)
    a, b, entry = mid(q.get(BEFORE)), mid(q.get(5)), q.get(15)
    if a is None or b is None or mid(entry) is None or entry.get("status") != "active" or q[BEFORE]["end"] > story["seen"] + 60 * BEFORE:
        return None
    if round(abs(b - a), 6) < MOVE_MIN or round(entry["ask"] - entry["bid"], 6) > SPREAD_MAX or link["closes"] <= story["seen"] + 86400:
        return None
    side = "yes" if b > a else "no"
    price, size = (entry["ask"], entry.get("ask_size")) if side == "yes" else (1 - entry["bid"], entry.get("bid_size"))
    qty = int(min(SIZE, size or 0))
    if qty < 1 or not .05 <= round(price, 6) <= .95:
        return None
    return dict(id=story["id"], event=link["event"], series=link["series"], ticker=link["ticker"], side=side, price=round(price, 4), qty=qty, mult=link.get("mult", 1.), fee=fee(price, qty, link.get("mult", 1.)), ts=entry["ts"], move=round(b - a, 4))


def finish(trade, quotes):
    """Profit in dollars from selling at the bid a day later, or from settlement if that came first, and when that was known. (None, None) while it is open."""
    for x in sorted((x for x in quotes if x["id"] == trade["id"] and x["ticker"] == trade["ticker"] and x["after"] == AFTER[-1]), key=lambda x: x["ts"]):
        worth = {"yes": 1., "no": 0.}.get(x.get("result"), x.get("settled") if x.get("result") else None)  # other results, such as a split, pay the settlement value
        if worth is not None:
            return trade["qty"] * ((worth if trade["side"] == "yes" else 1 - worth) - trade["price"]) - trade["fee"], x["ts"]
        if x.get("status") == "active" and x.get("bid") is not None and x.get("ask") is not None:
            out = max(0, x["bid"] if trade["side"] == "yes" else 1 - x["ask"] if x["ask"] else 0)
            return trade["qty"] * (out - trade["price"]) - trade["fee"] - (fee(out, trade["qty"], trade.get("mult", 1.)) if 0 < out < 1 else 0), x["ts"]
    return None, None


def trades(stories, quotes):
    """Every trade of the rule in time order, at most one per event in seven days."""
    by, last, out = defaultdict(list), {}, []
    for x in quotes:
        by[x["id"]].append(x)
    for a in stories:
        at = max((x["ts"] for x in by[a["id"]] if x["after"] == 15), default=None)
        t = at and decide(a, by[a["id"]], at)
        if t:
            out.append((t, by[a["id"]]))
    keep = []
    for t, q in sorted(out, key=lambda x: x[0]["ts"]):
        if t["ts"] - last.get(t["event"], -1e18) >= AGAIN:
            last[t["event"]] = t["ts"]
            profit, closed = finish(t, q)
            keep.append(t | dict(profit=profit, closed=closed))
    return keep


def moment(rows):
    """When the sample was first large enough, or None. Trades count from the time their result was known."""
    n, series = 0, set()
    for r in sorted((r for r in rows if r["profit"] is not None and r["closed"] <= END), key=lambda r: r["closed"]):
        n += 1
        series.add(r["series"])
        if n >= NEED and len(series) >= NEED_SERIES:
            return r["closed"]


def judge(rows, now, n=10000, seed=5):
    """The single look, at the moment the plan names, however late it is run. Before that it only says how far along the test is, without any profit."""
    cut = moment(rows)
    at = cut or min(now, END)
    rows = [r if r["profit"] is not None and r["closed"] <= at else r | dict(profit=None) for r in rows if r["ts"] <= at]
    done = [r for r in rows if r["profit"] is not None]
    series = {r["series"] for r in done}
    if not cut and now < END:
        return dict(ready=False, finished=len(done), series=len(series), text=f"Not yet: {len(done)} of {NEED} trades finished, in {len(series)} of {NEED_SERIES} series.")
    if len(done) < FEWEST or len(series) < NEED_SERIES:
        return dict(ready=True, passed=False, finished=len(done), series=len(series), text="Not enough data by the end date.")
    groups = defaultdict(lambda: [0., 0.])
    for r in rows:
        if r["profit"] is None and at - r["ts"] < 2 * 86400:
            continue  # its day is not over
        g, cost = groups[r["series"]], r["qty"] * r["price"] + r["fee"]
        g[0] += -cost if r["profit"] is None else r["profit"]
        g[1] += cost
    g, rng = list(groups.values()), random.Random(seed)  # nosec B311
    draws = []
    for _ in range(n):
        pick_ = rng.choices(g, k=len(g))
        draws.append(sum(x[0] for x in pick_) / sum(x[1] for x in pick_))
    draws.sort()
    lo, hi = draws[int(.005 * n)], draws[int(.995 * n) - 1]
    return dict(ready=True, passed=lo > 0, finished=len(done), series=len(series), cut=at, roi=sum(x[0] for x in g) / sum(x[1] for x in g), low=lo, high=hi, tried=1, text="Scored. The results auditor must agree before a pass counts.")


def look():
    """Score once and keep the answer. A saved result is shown again and never replaced."""
    if RESULT.exists():
        return json.loads(RESULT.read_text())
    now, stories = time.time(), list(news.read_lines(STORIES))
    out = judge(trades(stories, list(news.read_lines(QUOTES))), now)
    if out["ready"]:
        codes = sorted({a.get("code") or "none" for a in stories if a.get("priced") and a["seen"] <= out.get("cut", END)})
        out |= dict(scored=now, codes=codes, same_rules=len(codes) == 1, passed=out["passed"] and len(codes) == 1)
        with RESULT.open("x") as f:
            json.dump(out, f, indent=1)
    return out


# ---------- prices ----------
def dollars(d, *keys):
    for k in keys:
        try:
            return float(d[k])
        except (KeyError, TypeError, ValueError):
            pass
    return None


def candle_before(candles, end):
    """Bid and ask of the last candle that was complete at `end`."""
    c = max((c for c in candles if c.get("end_period_ts", 9e18) <= end), key=lambda c: c["end_period_ts"], default=None)
    return c and dict(end=c["end_period_ts"], bid=dollars(c.get("yes_bid") or {}, "close_dollars"), ask=dollars(c.get("yes_ask") or {}, "close_dollars"))


class Prices(threading.Thread):
    """Logs the quotes the test needs. Every Kalshi request of this program goes through `api`, which allows 0.3 a second."""
    def __init__(self):
        super().__init__(daemon=True)
        self.jobs, self.lock, self.wake, self.api, self.error = [], threading.Lock(), threading.Event(), None, ""

    def kalshi(self):
        with self.lock:
            if not self.api:
                from .kalshi import Kalshi, Limiter
                self.api = Kalshi()
                self.api.lim = Limiter(RATE, lo=.05, hi=RATE)
            return self.api

    def add(self, sid, seen, tickers):
        with self.lock:
            self.jobs.append(dict(id=sid, seen=seen, tickers=list(tickers), h=0, before=False))
        self.wake.set()

    def due(self, now):
        return [j for j in self.jobs if j["h"] < len(AFTER) and now >= max(j["seen"] + 60 * AFTER[j["h"]], j.get("again", 0))]

    def step(self, now):
        with self.lock:
            due = self.due(now)
            early = [j for j in self.jobs if not j["before"]]
        if due:
            self.quotes(due)
        if early:  # after the quotes: candles stay available, quotes do not
            self.candles(early)
        with self.lock:
            self.jobs = [j for j in self.jobs if j["h"] < len(AFTER)]

    def quotes(self, due):
        want, got = sorted({t for j in due for t in j["tickers"]}), {}
        for i in range(0, len(want), 100):
            r = self.kalshi().get("/markets", tickers=",".join(want[i:i + 100]), limit=100)
            at = time.time()
            got |= {m["ticker"]: dict(ts=at, bid=dollars(m, "yes_bid_dollars"), ask=dollars(m, "yes_ask_dollars"), bid_size=dollars(m, "yes_bid_size_fp"), ask_size=dollars(m, "yes_ask_size_fp"),
                                      status=m.get("status"), result=m.get("result") or None, settled=dollars(m, "settlement_value_dollars")) for m in r["markets"]}
        rows, moved = [], []
        for j in due:
            after = AFTER[j["h"]]
            at, wait = j["seen"] + 60 * after, []
            for t in j["tickers"]:
                q = got.get(t) or dict(ts=time.time(), bid=None, ask=None, bid_size=None, ask_size=None, status="not found", result=None)
                if after == AFTER[-1] and q["status"] != "active" and not q["result"] and q["ts"] < at + GIVE_UP:
                    wait.append(t)  # closed and waiting for its result
                    continue
                rows.append(dict(id=j["id"], ticker=t, after=after, due=at, late=q["ts"] - at > (LAST_LATE if after == AFTER[-1] else LATE), **q))
            moved.append((j, wait))
        news.append(QUOTES, rows)
        for j, wait in moved:
            if wait:
                j["tickers"], j["again"] = wait, time.time() + 3600
            else:
                j["h"] += 1

    def candles(self, jobs):
        """The price an hour before each story, from candles that had already ended by then."""
        failed = None
        for j in jobs:  # one story a request: Kalshi refuses more than 10,000 candles at once
            if time.time() > j["seen"] + 60 * AFTER[2] + LATE:
                j["before"] = True  # too late to be used in a decision
                continue
            if self.due(time.time()):  # quotes cannot be asked for later, candles can
                self.wake.set()
                break
            end = int(j["seen"] + 60 * BEFORE)
            try:
                r = self.kalshi().get("/markets/candlesticks", market_tickers=",".join(j["tickers"]), start_ts=end - 6 * 3600, end_ts=end, period_interval=1) or {}
            except Exception as e:  # the other stories still get theirs
                failed = e
                continue
            got = {m["market_ticker"]: m.get("candlesticks") or [] for m in r.get("markets", [])}
            news.append(QUOTES, [dict(id=j["id"], ticker=t, after=BEFORE, due=end, ts=time.time(), **(candle_before(got.get(t, []), end) or dict(end=None, bid=None, ask=None))) for t in j["tickers"]])
            j["before"] = True
        if failed:
            raise failed

    def run(self):
        while not stopped.is_set():
            self.wake.wait(5)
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


def unfinished(stories, quotes, now):
    """The price jobs a restart has to carry on with."""
    out = {a["id"]: dict(id=a["id"], seen=a["seen"], tickers=[x["ticker"] for x in a["links"]], h=0, before=False) for a in stories if a.get("priced") and a["seen"] > now - 86400 - GIVE_UP}
    got = defaultdict(set)
    for q in quotes:
        if q.get("id") in out:
            got[q["id"], q["after"]].add(q["ticker"])
    for j in out.values():
        j["before"] = bool(got[j["id"], BEFORE])
        j["h"] = next((h for h, a in enumerate(AFTER) if not set(j["tickers"]) <= got[j["id"], a]), len(AFTER))
        if j["h"] < len(AFTER):
            j["tickers"] = [t for t in j["tickers"] if t not in got[j["id"], AFTER[j["h"]]]] if j["h"] == len(AFTER) - 1 else j["tickers"]
    return [j for j in out.values() if j["h"] < len(AFTER)]


# ---------- the reader ----------
def feeds():
    """The feeds and the posts reader, which belong to other modules. Either may be missing."""
    notes, sources, read = [], [], None
    try:
        from .news_sources import SOURCES
        sources = [tuple(x) for x in SOURCES if len(x) == 4]
    except Exception as e:
        notes.append(f"The feed list could not be loaded ({type(e).__name__}).")
    try:
        from .news_posts import read
    except Exception as e:
        notes.append(f"The posts reader could not be loaded ({type(e).__name__}).")
    return sources, read, notes


class Reader:
    def __init__(self):
        self.http, self.state = news.client(), news.load(SOURCE_STATE, {})
        self.sources, self.posts, self.missing = feeds()
        now = time.time()
        rows = list(news.read_lines(STORIES))
        self.since = min((a["seen"] for a in rows if a.get("priced")), default=None)
        self.logged = sum(bool(a.get("priced")) for a in rows)
        self.stories = [a for a in rows if a["seen"] > now - KEEP]
        self.ids = dict.fromkeys(self.state.pop("ids", []) + [a["id"] for a in rows])
        self.prices, self.matcher, self.listed, self.events, self.read = Prices(), None, 0, 0, 0
        self.mults, self.mults_at = {}, 0
        self.prices.jobs = unfinished(rows, news.read_lines(QUOTES), now)

    # the back-off and the feed reading are the older reader's own
    guarded, bad, feed = news.Reader.guarded, news.Reader.bad, news.Reader.feed

    def refresh(self, age=3600):
        """A new market list at most once an hour. An old list is better than none."""
        try:
            d = markets.universe(age, self.prices.kalshi(), info=True)
        except Exception as e:
            self.prices.fail(e)
            d = markets.stored()
        if time.time() - self.mults_at > 86400:
            try:
                self.mults = {s["ticker"]: float(s["fee_multiplier"]) for s in self.prices.kalshi().get("/series")["series"]}
                self.mults_at = time.time()
            except Exception as e:  # the usual fee is assumed until it works
                self.prices.fail(e)
        if d["events"] and (d["ts"] != self.listed or not self.matcher):
            self.matcher, self.listed = Matcher(d["events"], time.time()), d["ts"]
            self.events = len(self.matcher.rows)

    def web(self, now):
        """Headlines worldwide, from GDELT's list for each minute. Those that match no market are dropped at once."""
        def work(s):
            out, end = [], int(now // 60) - 5
            for m in range(max(s.get("minute", 0) + 1, end - 60), end + 1):
                if stopped.is_set():
                    break
                try:
                    code, head, body = news.fetch(self.http, time.strftime(news.WEB_URL, time.gmtime(m * 60)), ["data.gdeltproject.org"], cap=10_000_000)
                    if code not in (200, 404):  # 404: no file for that minute
                        self.bad(s, code, head)
                except Exception:
                    if out:
                        return out  # keep what was matched; the next round starts at the failed minute
                    raise
                if code == 200:
                    try:
                        text = zlib.decompressobj(31).decompress(body, 60_000_000).decode(errors="replace")
                    except zlib.error:  # a damaged file is skipped
                        text = ""
                    for x in text.splitlines():
                        try:
                            r = json.loads(x)
                        except ValueError:
                            continue
                        if isinstance(r, dict) and r.get("lang") == "en" and r.get("title") and not news.JUNK.match(str(r["title"])):
                            self.read += 1
                            if self.matcher.find(str(r["title"])[:400], now):
                                a = news.story(dict(title=str(r["title"]), link=r.get("url"), date=str(r.get("date") or "")), news.WEB, "web", now)
                                if a and not news.stale(a["title"], a["url"], now):
                                    out.append(a)
                s["minute"] = m
                stopped.wait(.3)
            return out
        return work

    def people(self, now):
        def work(s):
            box = s.setdefault("box", {})
            out = [news.story(r, str(r.get("source") or "Posts")[:80], str(r.get("about") or "posts")[:40], now) for r in self.posts(box, now, self.http)]
            if box.get("error") and not out:
                raise news.Refused(str(box["error"]))
            return [a for a in out if a]
        return work

    def link(self, a, now):
        """The same story as listed, with the markets it is about, or None."""
        found = self.matcher.find(a["title"], now)
        if not found:
            return None
        links = [dict(event=e["event"], series=e["series"], title=news.clean(e["title"], 120), category=e["category"], ticker=t, mult=self.mults.get(e["series"], 1.), closes=next(closes(m) for m in e["markets"] if m["ticker"] == t)) for e, t in found]
        return {k: a[k] for k in ("id", "title", "url", "source", "about", "ts", "seen")} | dict(event=None, code=CODE, links=links)

    def cycle(self, force=False, age=3600):
        self.refresh(age)
        if not self.matcher:
            self.publish()
            return []
        new, priced = [], 0
        jobs = [(n, every, self.feed(n, about, url, time.time())) for n, about, url, every in self.sources]
        jobs += [("Posts", 300, self.people)] * bool(self.posts) + [(news.WEB, 300, self.web)]
        for name, every, work in jobs:
            if stopped.is_set():
                break
            now = time.time()
            if work in (self.people, self.web):
                work = work(now)
            for a in self.guarded(name, every, now, force, work):
                if a["id"] in self.ids:
                    continue
                self.ids[a["id"]] = None
                self.read += name != news.WEB
                a = self.link(a, now)
                if not a:
                    continue
                a["seen"] = time.time()  # reading every source takes minutes: the clock starts when this story is handled
                a["live"] = self.state[name]["gap"] <= 1.5 * every + 1200 and a["seen"] - a["ts"] <= 7200
                evs = {x["event"] for x in a["links"]}
                twin = next((b for b in self.stories + new if not b.get("same") and evs & {x["event"] for x in b["links"]} and news.same_story(a, b)), None)
                if twin:
                    a["same"] = twin["id"]
                a["priced"] = bool(a["live"] and not twin and priced < PER_CYCLE)
                new.append(a)
                news.append(STORIES, [a])
                if a["priced"]:
                    priced += 1
                    self.logged, self.since = self.logged + 1, self.since or a["seen"]
                    self.prices.add(a["id"], a["seen"], [x["ticker"] for x in a["links"]])
        self.stories = [a for a in self.stories + new if a["seen"] > time.time() - KEEP]
        self.ids = dict.fromkeys(list(self.ids)[-50_000:])
        news.save(SOURCE_STATE, self.state | dict(ids=list(self.ids)))
        self.publish()
        return new

    def publish(self):
        names = [x[0] for x in self.sources] + ["Posts"] * bool(self.posts) + [news.WEB]
        src = [dict(name=n, ok="ok" in self.state.get(n, {}) and not self.state[n].get("fails"), ts=self.state.get(n, {}).get("ok")) for n in names]
        news.save(VIEW, view(self.stories, src, self.missing, self.events, self.logged, self.since, time.time()))


def view(stories, sources, notes, events, logged, since, now):
    """What a page may show: stories and counts. No price and no result, because the test is read once."""
    own = [a for a in stories if not a.get("same") and a["ts"] > now - 86400]
    count = Counter(a["links"][0]["category"] or "Other" for a in own)
    bad = [x["name"] for x in sources if not x["ok"]]
    head = f"{len(own)} stories in the last day are about something Kalshi has a market on." if own else "No matching stories in the last day yet."
    return dict(ts=now, headline=head, sources=sources, notes=notes + ([f"Not answering: {', '.join(bad)}."] if bad else []), events_watched=events, by_category=dict(count.most_common()),
                stories=[dict(title=a["title"], url=a["url"], source=a["source"], ts=a["ts"], seen=a["seen"], events=[{k: x[k] for k in ("event", "title", "category", "ticker")} for x in a["links"]])
                         for a in sorted(own, key=lambda a: -a["ts"])[:300]],
                test=dict(logged=logged, since=since, text="Collecting stories and the prices around them. The result is read once, after 200 trades of one fixed rule or on June 30, 2027. "
                                                           "Until then nothing here says a price is wrong."))


def full():
    return sum(f.stat().st_size for f in DIR.glob("*.json*")) > MAX_LOGS or shutil.disk_usage(DATA).free < MIN_FREE


def run(once=False):
    if not pid.claim(PID, "news_wide"):
        sys.exit("This news reader is already running.")
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: stopped.set())
    r = Reader()
    if once:
        new = r.cycle(force=True, age=6 * 3600)
        try:
            r.prices.step(time.time())
        except Exception as e:
            r.prices.fail(e)
        print(json.dumps(dict(read=r.read, linked=len(new), repeats=sum("same" in a for a in new), priced=sum(a["priced"] for a in new), events_watched=r.events,
                              by_category=Counter(a["links"][0]["category"] for a in new if "same" not in a), by_source=Counter("GDELT" if a["about"] == "web" else a["source"] for a in new),
                              failed={k: v.get("error") for k, v in r.state.items() if isinstance(v, dict) and v.get("fails")}, notes=r.missing), indent=1))
        return
    r.prices.start()
    last, why = 0, "stopped"
    while not stopped.is_set():
        if time.time() - last >= 300:
            last = time.time()
            try:
                r.cycle()
            except Exception as e:  # keep going, but show it
                print(time.strftime("%F %T"), "cycle", type(e).__name__, str(e)[:200], flush=True)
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
        print("stopping" if pid.stop(PID, "news_wide") else "not running")
    elif a == "judge":
        print(json.dumps(look(), indent=1))
    elif a in ("once", "run"):
        try:
            run(a == "once")
        finally:
            pid.release(PID)  # only removes our own
    else:
        sys.exit(__doc__)
