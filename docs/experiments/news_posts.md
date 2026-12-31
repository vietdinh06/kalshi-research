# Public social posts as a news source

Code: `kalshiquant/news_posts.py`, tests: `tests/test_news_posts.py`. Terms and developer pages were read on 2026-12-30.

This is a source of text, not a signal. Nothing here shows that any post moves a Kalshi price, and it is not advice to buy or sell.

## Services

| Service | What its rules say | Decision |
|---|---|---|
| Bluesky public read API, `public.api.bsky.app` | `robots.txt`: crawling the public parts of the API is allowed, HTTP 429 means back off, up to a handful of concurrent requests should be ok. [Rate limits](https://docs.bsky.app/docs/advanced-guides/rate-limits): public endpoints take no authentication, are cached, have "generous" limits. [Terms](https://bsky.social/about/support/tos) (last updated 2025-08-14) and Community Guidelines (2025-09-19): no ban on automated reading found by searching them. [Developer Guidelines](https://docs.bsky.app/docs/support/developer-guidelines): no spam or automated interactions; apps must be able to delete content a user asks to have deleted; further duties (reporting, blocking, public contact address) are written for apps with users. | Used. One request at a time, each account at most once in 5 minutes. |
| Hacker News official API, `hacker-news.firebaseio.com/v0` | [API notes](https://github.com/HackerNews/API): "There is currently no rate limit." The [Y Combinator terms](https://www.ycombinator.com/legal/) (Hacker News part updated November 2026) forbid scraping and robots on "the Site". The API is the access Hacker News publishes for programs; the website itself is never fetched. | Used, API only. Front page (first 30), each item read once. |
| Mastodon | Each server sets its own terms. mstdn.social's forbid automated systems and scrapers. mastodon.social's `robots.txt` bars crawlers that collect for model training. journa.host publishes no terms through its API. | Not used. It would need a review per server, and the newsrooms wanted here post on Bluesky. |
| Reddit, X, Facebook, Instagram, TikTok | Need a login, key or approval, or forbid automated reading (ruled out in the task; their terms were not re-read). | Not used. |

## What is kept

Text (the post, and the headline of an article it links), the post's address and its time. No profile data, no replies, reposts or pinned posts, no Hacker News user names. The `state` dict holds, for each account, the newest time seen, the next time to ask and the last error.

Limits to know:
- A post deleted after it was read stays in whatever the caller saved until the caller drops it. Deletions are not checked. If these rows are ever shown to anyone else, that must be added first.
- A read returns at most the newest 30 posts of an account, so a long gap loses posts from busy accounts.
- The time is the earlier of the author's creation time and Bluesky's indexing time.
- A Hacker News row carries the submission time, which can be days before the story reaches the front page. Do not treat it as fresh news.

## Measured on one real run (2026-12-30, a holiday week, so volumes may be low)

- First read, 77 of 77 accounts, no failures, 25.8 s: 875 rows from the past day (politics 299, companies 184, science and technology 105, entertainment 99, sports 83, economics 47, weather 28, Hacker News 30).
- Later reads took 20 to 23 s and returned 1 to 15 new posts per five minutes.
- A post is read up to one polling interval (5 minutes) plus the length of a read after it appears. The API's cache header is 30 s. The age of new posts and any missed posts were not measured over a long run.

## How accounts were confirmed

Each handle was looked up through `app.bsky.actor.getProfiles` on 2026-12-30 (nothing from the profiles is stored).

- "Own domain": the handle is the organisation's domain, which Bluesky accepts only after a DNS or well-known-file proof of control.
- Handles ending `bsky.social` prove nothing by themselves. Each one listed carries a valid Bluesky verification badge, and the reason column names who issued it.
- `DIDS` pins the account behind each handle. A handle that later points to another account is not read and shows an error.
- Inactive or empty accounts were left out. Individuals are included only when they are journalists writing publicly on their beat (and one long-running economic data blog).

## Accounts

| Handle | Category | Why |
|---|---|---|
| apnews.com | politics | wire newsroom, own domain |
| reuters.com | politics | wire newsroom, own domain |
| npr.org | politics | public radio newsroom, own domain |
| nytimes.com | politics | newspaper, own domain |
| washingtonpost.com | politics | newspaper, own domain |
| theguardian.com | politics | newspaper, own domain |
| axios.com | politics | newsroom, own domain |
| politico.com | politics | politics newsroom, own domain |
| thehill.com | politics | politics newsroom, own domain |
| cbsnews.com | politics | broadcast newsroom, own domain |
| nbcnews.com | politics | broadcast newsroom, own domain |
| pbsnews.org | politics | public broadcaster, own domain |
| semafor.com | politics | newsroom, own domain |
| latimes.com | politics | newspaper, own domain |
| propublica.org | politics | non-profit investigative newsroom, own domain |
| votebeat.org | politics | election administration newsroom, own domain |
| ballotpedia.org | politics | election reference publisher, own domain |
| cookpolitical.com | politics | election ratings publisher, own domain |
| scotusblog.com | politics | Supreme Court newsroom, own domain |
| electionmaps.uk | politics | UK election data publisher, own domain |
| gelliottmorris.com | politics | data journalist on polling, own domain, verified by Bluesky |
| taniel.bsky.social | politics | election results reporter, verified by Bluesky |
| aedwardslevy.bsky.social | politics | polling editor, verified by CNN |
| kyledcheney.bsky.social | politics | Politico legal reporter, verified by Bluesky |
| sahilkapur.bsky.social | politics | NBC News politics reporter, verified by NBC News |
| espn.com | sports | sports newsroom, own domain |
| theathletic.com | sports | sports newsroom, own domain |
| theathleticfc.bsky.social | sports | The Athletic soccer desk, verified by Bluesky |
| nba.com | sports | the league itself, own domain |
| defector.com | sports | sports newsroom, own domain |
| brucefeldmancfb.bsky.social | sports | college football reporter, verified by The Athletic |
| sandonfl.bsky.social | sports | NFL reporter, verified by The Athletic |
| nbasarah.bsky.social | sports | NBA reporter, verified by Bluesky |
| awfulannouncing.bsky.social | sports | sports media newsroom, verified by Bluesky |
| federalreserve.gov | economics | Board of Governors, government domain |
| newyorkfed.org | economics | Federal Reserve Bank of New York, own domain |
| marketplace.org | economics | public radio economics newsroom, own domain |
| nber.org | economics | research body that dates recessions, own domain |
| piie.com | economics | economics research institute, own domain |
| economist.com | economics | newsroom, own domain |
| calculatedrisk.bsky.social | economics | long-running economic data blog, verified by Bluesky |
| jeffstein.bsky.social | economics | Washington Post economics reporter, verified by the Post |
| nws.noaa.gov | weather | US National Weather Service, government domain |
| ecmwf.int | weather | European weather forecasting centre, own domain |
| metoffice.gov.uk | weather | UK Met Office, government domain |
| weathernetwork.bsky.social | weather | weather broadcaster, verified by Bluesky |
| sonofjud.bsky.social | weather | weather reporter, verified by The New York Times |
| deadline.com | entertainment | trade newsroom, own domain |
| thr.com | entertainment | The Hollywood Reporter, own domain |
| billboard.com | entertainment | music trade and chart publisher, own domain |
| rollingstone.com | entertainment | magazine, own domain |
| indiewire.com | entertainment | film trade newsroom, own domain |
| vulture.com | entertainment | culture newsroom, own domain |
| ew.com | entertainment | Entertainment Weekly, own domain |
| techcrunch.com | science and technology | technology newsroom, own domain |
| theverge.com | science and technology | technology newsroom, own domain |
| arstechnica.com | science and technology | technology newsroom, own domain |
| wired.com | science and technology | magazine, own domain |
| 404media.co | science and technology | technology newsroom, own domain |
| engadget.com | science and technology | technology newsroom, own domain |
| technologyreview.com | science and technology | MIT Technology Review, own domain |
| jasonschreier.bsky.social | science and technology | Bloomberg games reporter, verified by Bluesky |
| nature.com | science and technology | journal newsroom, own domain |
| science.org | science and technology | journal newsroom, own domain |
| newscientist.com | science and technology | magazine, own domain |
| quantamagazine.org | science and technology | science newsroom, own domain |
| nasaspaceflight.com | science and technology | spaceflight newsroom, own domain |
| spaceflightnow.com | science and technology | spaceflight newsroom, own domain |
| bloomberg.com | companies | business newsroom, own domain |
| wsj.com | companies | business newspaper, own domain |
| financialtimes.com | companies | business newspaper, own domain |
| cnbc.com | companies | business broadcaster, own domain |
| businessinsider.com | companies | business newsroom, own domain |
| fortune.com | companies | business magazine, own domain |
| forbes.com | companies | business magazine, own domain |
| fastcompany.com | companies | business magazine, own domain |
| theinformation.com | companies | technology business newsroom, own domain |
