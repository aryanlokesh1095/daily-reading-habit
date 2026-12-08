# The Bookshelf and Lucky (optional)

Micky's board has a sixth view, **Bookshelf**, run by a second agent called Lucky (rename it with `book_agent_name` in `[theme]`). Lucky suggests books from your answers and from what Micky learned about your reading, gets free and legal copies of the ones you approve, and puts them in a built-in reader with a 10-pages-a-day goal on the Scorecard. Everything is in `lucky/`. It's **off by default**.

## What Lucky does
- **Once a week** (`bookshelf-weekly`): up to 3 suggestions, scored out of 60 against `lucky/profile.md` and Micky's taste feed (`meta/taste_for_lucky`), each with 2–4 reasons; fetches books you approved.
- **Other days** (`bookshelf-daily-fetch`): only fetches books you approved; stops at once if there are none.
- **One book at a time:** the next book comes up when you finish (or set aside) the current one.

## Safety rules
- **Free and legal downloads only:** Standard Ebooks, Project Gutenberg (and its mirror) and OpenStax, nothing else (`lucky/shelf_net.py`). A book is fetched only if every author and translator died more than `pd_years` ago where you live (`[bookshelf]` in `config.toml`; `fetch_book.py` enforces it and refuses when it can't confirm).
- **Paid picks are links only**, from `buy_links.py`: your Amazon store, Google Play Books and Apple Books. Lucky never buys, never asks for payment details, never removes DRM, and the board shows no other shop links.
- **Your uploads:** "Add a book I own" takes DRM-free PDFs and EPUBs; files with DRM are refused.
- Lucky never writes Micky's data or your documents (answers, decisions, requests, progress, uploads).

## Turning it on
1. In `config.toml`: `lucky = true`, and fill `[bookshelf]` (`pd_years`, `pd_region`, `store_country`, `amazon_domain`, `currency_symbol`).
2. Fill `lucky/profile.md` (or leave it and answer Lucky's questions on the Bookshelf tab).
3. Run `python setup.py --force` and republish `build/micky-board.html` (this turns the tab on).
4. Create the two scheduled tasks from `build/bookshelf-weekly-prompt.md` and `build/bookshelf-daily-fetch-prompt.md`.
5. The first search downloads Project Gutenberg's catalogue into `lucky/data/` (about 20 MB, a few minutes).

## When it's off
The Bookshelf tab, the "Add a book I own" button and the Learning tab's "What Micky passes to Lucky" are hidden, the Lucky code in the board does nothing, the Scorecard tracks news minutes only, and the daily run skips every Lucky step.
