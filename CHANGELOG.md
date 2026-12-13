# Changelog

Notable changes to the Micky template. Every change is also a commit; see the repo's history for the details.

## 1.1.0 (2026-12-13)
- Board: "I didn't read it" now takes a piece out of Currently reading (back to Selected or Not yet started, or archived if time was logged), and a new "Skip it" saves Not for me and clears it. Both are on the back-from-reading sheet and on Currently reading cards.
- Never suggest what you already read: the collector drops pieces you finished, archived, read in part or marked Not for me, even under another address or a Google News link (`read_before.py`). The editor also sees your last 14 days of finished pieces and keeps follow-up articles on the same story out of the picks.

## 1.0.0 (2026-12-08)
First public release.
- Daily reading run: collect from your sources, four parallel scorers plus an editor, strict link verification, a private claude.ai board and an optional morning email.
- Learning loop: reactions, questions, weekly and monthly reviews, and "new topics to try".
- Mail guard hook: one email a day to the owner only; board writes and browser use limited; fails closed until configured.
- Optional Bookshelf with Lucky, a book agent: weekly picks, free and legal downloads checked against your country's copyright term, paid picks as genuine store links only.
- Template settings: agent names, colors and fonts (`[theme]`), topics, sources, reading profile and bookshelf region, applied by `setup.py`.
