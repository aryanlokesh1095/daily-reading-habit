# Micky runs on free things only

Micky's rule: it is a personal project and must cost nothing extra. Before adding any new service, feed or tool, check it against this list. If something needs payment, a paid plan, a credit card, or a sign-up key you haven't created, don't use it: say so and propose a free option.

| Part | What it uses | Cost |
|---|---|---|
| News sources | Publishers' own RSS feeds | Free, no account |
| Blocked or no-feed sites | Google News RSS search, plus Google's public link decoder | Free, no key |
| Videos | YouTube channel RSS feeds (no YouTube API) | Free, no key |
| Scripts | Python 3.11+ standard library only (no pip packages) | Free |
| Phishing protection | OpenPhish community feed and Phishing.Database (GitHub), downloaded daily | Free, no key |
| Saved-link post checks | X, YouTube, Reddit and TikTok's public oEmbed endpoints (embed info for public posts) | Free, no key |
| Certificate checks | Python's built-in TLS (the Windows certificate store on Windows, the system store elsewhere) | Free |
| Real-browser link checks | Claude desktop app's built-in browser | Included in the app |
| Scoring, run, reviews | The daily scheduled Claude Code task, on your existing Claude plan (no API key, no pay-per-use billing) | No extra charge; it counts toward the plan's normal usage |
| Dashboard and database | Claude artifact with its built-in database | Included with the Claude account |
| Morning email | Gmail through the Claude Gmail connector | Free |
| Articles | Paywalled ("yes") pieces are never picked, used as the bonus or emailed; metered sites (a few free articles a month) are allowed | Free to read |

Considered and **not used** because they aren't free without sign-ups: URLhaus downloads (now need an abuse.ch key), Google Safe Browsing (needs a Google Cloud project and API key), paid news APIs, and any paid subscription.
