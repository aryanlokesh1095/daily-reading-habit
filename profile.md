# Micky: your reading profile

Micky reads this file before scoring. **Stated** preferences come from you (fill them in at setup, and from your answers on the board later). **Learned** preferences come from your reactions on the board; the `micky-learner` sub-agent adds them, and each learned line names its evidence. When stated and learned preferences conflict, the most recent evidence wins, and Micky says so on the board's Learning tab.

> SETUP: replace every `<...>` below with your own words. Keep the headings, the rubric table and the explore markers as they are: the scripts and sub-agents rely on them. Topic keys must match `topics.toml`.

## Who you are
- <One line on what you do and where you read from, e.g. "A product designer in Berlin who follows US and EU tech policy.">
- <Why you read: stay informed, think more sharply, get better at work, pleasure, ...>
- Has about **30 minutes a day**: Micky picks roughly **5–8 items** that add up to no more than 30 minutes, and scores everything else.

## Topics
- **Core** (Interest 22–35): <topic keys from topics.toml you most want, e.g. ai · science · politics>
- **Sometimes** (Interest 12–25): <e.g. health · culture>
- **Rarely** (Interest 0–15): <e.g. none>

### Sub-interests
- **<Topic>:** <angles you want, angles to score lower>
- **Videos and podcasts:** only when exceptional (score 80+). Don't force a video into the picks otherwise.
- **Favourite / disliked writers or outlets:** none named yet.

<!-- explore:start (written by explore.py; don't edit by hand) -->
<!-- explore:end -->

## What makes a piece worth reading
1. **New facts / scoops**: original reporting, insider detail, data you haven't seen.
2. **Sharp argument**: a contrarian or well-argued opinion that could change your mind.
3. **Useful at work**: practical takeaways for <your job, e.g. "product design and research">.
4. **Deep explainer**: how something really works, its history, the bigger picture.

A piece with none of these hooks is noise, even when the topic matches: re-reported wire briefs, "what to know" round-ups, press-release rewrites, listicles, SEO filler.

## Viewpoints
Politics and policy: **the best arguments from across the spectrum**. Label opinion pieces Left, Center-left, Center, Center-right, Right or Libertarian. When the picks include an opinion piece on a contested issue, also offer the strongest piece from another viewpoint if one scored 60 or higher.

## Access
**No paywalled subscriptions.** Paywalled and metered pieces lose points (see Ease below). Prefer the free version of the same story.

## Scoring rubric: 0–100, four parts
| Part | Points | What earns them |
|---|---|---|
| Interest | 0–35 | Topic fit plus learned taste (topic, source, format and hook affinities in `data/taste.json`). |
| Hook | 0–30 | Strength of the best hook above. A real scoop or a strong argument scores 25–30; a generic update scores under 10. |
| Quality | 0–20 | Depth, original work, source track record, author expertise. Wire rewrites and listicles score under 8. |
| Ease | 0–15 | Free and fits the time budget = 15. Metered = 8. Hard paywall = 3. Over 30 minutes long: −3 (unless it's a must-read). |

Verdict bands: **85+ Must read** · **70–84 Worth reading** · **50–69 Skim** · **under 50 Skip**.

Each item also gets:
- `why`: one line, at most 18 words, saying why to read it or skip it. Concrete, never generic.
- `interesting`: for items scoring 50 or higher, 1–2 sentences on what's actually interesting in it: the new fact, the argument, or the takeaway. Leave it empty below 50.
- `hook`: one of `scoop`, `argument`, `useful`, `explainer`, `none`.
- `minutes`: estimated read or watch time.
- `lean`: viewpoint label, for opinion pieces only.

## Picks for the day
- The top items by score, at most 30 minutes in total (enforced in `build_day.py`; no single pick over 20 minutes). At most 3 picks from any one topic.
- One optional **bonus** long read or listen (over 20 minutes) outside the budget, when it scores 80 or more.
- At least one "useful at work" piece when one scores 60 or higher. A video only when one scores 80 or higher.
- One wildcard: a strong piece from a topic you haven't reacted to much, so the profile doesn't narrow too fast.

## Learned preferences
_Micky adds lines here as reactions come in, in the form: `- <preference> (evidence: N reactions, dates)`._
