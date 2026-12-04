"""Build the fit rating sheet: 20 real internship postings x your résumé, for you to rate 1-5.

    python -m eval.resume.make_fit_sheet [resume_file_in_private_folder]

Writes (gitignored) eval/resume/private/fit_postings.json and fit_ratings.csv. The sheet does not show the
parser's fit score, so it can't anchor your rating. Then run `python -m eval.resume.score`.
"""
from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

from app.sources import BoardsProvider, DEFAULT_BOARDS, INTERN_RE

PRIVATE = Path(__file__).parent / "private"
HOWTO = """Rate each pair 1-5 in the column your_rating_skills_fit_1to5: how well YOUR SKILLS AND BACKGROUND match
what the posting asks for. 1 = almost nothing matches, 3 = about half, 5 = you have nearly everything it asks.
Ignore location, visa, pay and graduation year: the hard rules handle those, and the fit score does not.
Open the url to read the posting. Leave a cell empty to skip a pair. Then run: python -m eval.resume.score
"""
TECH = re.compile(r"engineer|software|developer|data|machine learning|\bml\b|\bai\b|research|scien|analyst|backend|"
                  r"deploy", re.I)


def main(argv: list[str]) -> int:
    resume_file = argv[0] if argv else sorted(p.name for p in PRIVATE.glob("*.pdf"))[0]
    if not (PRIVATE / resume_file).exists():
        print(f"{resume_file} is not in {PRIVATE}")
        return 1
    p = BoardsProvider(DEFAULT_BOARDS, use_cache=False)
    per_board: list[list[dict]] = []
    for b in DEFAULT_BOARDS:
        try:
            leads = p.fetch(b)
        except Exception as e:
            print(f"skipped {b['slug']}: {e}")
            continue
        interns = sorted((l for l in leads if (INTERN_RE.search(l["title"]) or INTERN_RE.search(l.get("commitment") or ""))
                          and TECH.search(l["title"])), key=lambda l: l["url"])
        seen_titles, mine = set(), []
        for l in interns:
            key = re.sub(r"^year at \w+ - ", "", l["title"].lower())      # same role, longer programme
            if key in seen_titles:
                continue
            seen_titles.add(key)
            mine.append({"company": l["company"], "title": l["title"], "url": l["url"], "text": l["text"]})
        per_board.append(mine)
    rows = []   # round-robin across boards so one company does not fill the sheet
    while len(rows) < 20 and any(per_board):
        for mine in per_board:
            if mine and len(rows) < 20:
                rows.append(mine.pop(0))
    postings = {f"p{i + 1:02d}": r for i, r in enumerate(rows)}
    PRIVATE.mkdir(exist_ok=True)
    (PRIVATE / "fit_postings.json").write_text(json.dumps(postings, indent=1, ensure_ascii=False), encoding="utf-8")
    with (PRIVATE / "fit_ratings.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["pair_id", "resume_file", "company", "title", "url", "your_rating_skills_fit_1to5"])
        for pid, r in postings.items():
            w.writerow([pid, resume_file, r["company"], r["title"], r["url"], ""])
    (PRIVATE / "fit_ratings_HOWTO.txt").write_text(HOWTO, encoding="utf-8")
    print(f"{len(postings)} pairs written to {PRIVATE / 'fit_ratings.csv'} (résumé: {resume_file})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
