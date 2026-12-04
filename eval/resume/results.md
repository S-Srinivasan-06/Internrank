# Résumé parser eval

Run: `python -m eval.resume.score`. Real résumés and their labels stay in `eval/resume/private/` (gitignored); only these aggregate numbers are committed.

| Set | Files | Section F1 | Skills recall | Skills precision | Education exact |
|---|---|---|---|---|---|
| synthetic | 2 | 1.00 | 1.00 | 1.00 | 1.00 |
| real | 3 | 1.00 | 1.00 | 1.00 | 1.00 |

Targets: section F1 ≥ 0.9, skills recall ≥ 0.85, fit Spearman ≥ 0.6.

Fit vs your ratings: **not measured yet**. Rate the pairs in `eval/resume/private/fit_ratings.csv`.

**Read these numbers with care.**
- Real set: 3 older résumés of one person, from one template family. The labels were written by Claude Code before the parser existed and have not been checked by the owner.
- The skills vocabulary (`app/resume.py`) was written *after* reading those résumés, so skills recall on them is optimistic. A résumé the parser has never seen is the fair test.
- Synthetic set: 2 fictional résumés written together with their labels; they test edge cases (split name, dates column, DOCX, other heading names), not accuracy in general.
