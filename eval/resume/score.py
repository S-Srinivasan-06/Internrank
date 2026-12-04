"""Résumé parser eval.

    python -m eval.resume.score

Inputs:
  eval/resume/samples/        synthetic résumés + labels.json (committed)
  eval/resume/private/        real résumés + labels.json + fit_ratings.csv (gitignored, never committed)
Outputs:
  eval/resume/results.md      aggregate numbers only (committed)
  eval/resume/private/results_private.json   per-file detail (gitignored)

Metrics:
  section F1    micro F1 over (file, section) pairs: which standard sections the parser found vs the labels.
                It measures heading detection, not where each line ends up.
  skills recall labelled skills (the Technical Skills section, canonical names) found by the parser.
  education     degree, institution and graduation year all correct.
  fit Spearman  parser fit score vs the owner's 1-5 ratings on résumé x posting pairs (fit_ratings.csv).
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

from app import resume

HERE = Path(__file__).parent
SETS = {"synthetic": HERE / "samples", "real": HERE / "private"}
TARGETS = {"section_f1": 0.9, "skills_recall": 0.85, "fit_spearman": 0.6}


def ranks(xs: list[float]) -> list[float]:
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2 + 1       # average rank for ties
        i = j + 1
    return r


def spearman(a: list[float], b: list[float]) -> float | None:
    if len(a) < 3:
        return None
    ra, rb = ranks(a), ranks(b)
    ma, mb = sum(ra) / len(ra), sum(rb) / len(rb)
    cov = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    va, vb = sum((x - ma) ** 2 for x in ra) ** 0.5, sum((y - mb) ** 2 for y in rb) ** 0.5
    return None if va == 0 or vb == 0 else cov / (va * vb)


def found_sections(p: dict) -> set[str]:
    s = {k for k, v in p["sections"].items() if k != "contact" and v}
    if p["contact"]["email"] or p["contact"]["phone"]:
        s.add("contact")
    return s


def score_set(folder: Path) -> dict | None:
    labels_path = folder / "labels.json"
    if not labels_path.exists():
        return None
    labels = {k: v for k, v in json.loads(labels_path.read_text(encoding="utf-8")).items() if not k.startswith("_")}
    tp = fp = fn = 0
    sk_hit = sk_total = sk_pred = 0
    edu_ok = 0
    detail = {}
    for name, gold in labels.items():
        p = resume.parse((folder / name).read_bytes(), name)
        pred, want = found_sections(p), set(gold["sections"])
        tp, fp, fn = tp + len(pred & want), fp + len(pred - want), fn + len(want - pred)
        got = set(p["skills"])
        hit = [s for s in gold["skills"] if s in got]
        sk_hit, sk_total, sk_pred = sk_hit + len(hit), sk_total + len(gold["skills"]), sk_pred + len(got)
        e, ge = p["education"], gold["education"]
        ok = (e["degree"] == ge["degree"] and e["grad_year"] == ge["grad_year"]
              and ge["institution"].lower() in (e["institution"] or "").lower())
        edu_ok += ok
        detail[name] = {"extractor": p["extractor"], "split_words_fixed": p["split_words_fixed"],
                        "sections_extra": sorted(pred - want), "sections_missed": sorted(want - pred),
                        "skills_missed": [s for s in gold["skills"] if s not in got],
                        "skills_extra": sorted(got - set(gold["skills"])), "education": e, "education_ok": ok}
    prec, rec = tp / max(1, tp + fp), tp / max(1, tp + fn)
    return {"files": len(labels), "section_f1": 2 * prec * rec / max(1e-9, prec + rec),
            "skills_recall": sk_hit / max(1, sk_total), "skills_precision": sk_hit / max(1, sk_pred),
            "education_accuracy": edu_ok / max(1, len(labels)), "detail": detail}


def score_fit(folder: Path) -> dict | None:
    path, posts = folder / "fit_ratings.csv", folder / "fit_postings.json"
    if not path.exists() or not posts.exists():
        return None
    postings = json.loads(posts.read_text(encoding="utf-8"))
    col = "your_rating_skills_fit_1to5"
    rows = [r for r in csv.DictReader(path.open(encoding="utf-8")) if (r.get(col) or "").strip()]
    if not rows:
        return {"pairs": 0}
    profiles: dict[str, dict] = {}
    ours, theirs = [], []
    for r in rows:
        f = r["resume_file"]
        profiles.setdefault(f, resume.parse((folder / f).read_bytes(), f))
        post = postings[r["pair_id"]]
        s = resume.fit(profiles[f], f"{post['title']}\n{post['text']}")["score"]   # same input as the app
        ours.append(s if s is not None else 0)
        theirs.append(float(r[col]))
    return {"pairs": len(rows), "fit_spearman": spearman(ours, theirs)}


def main() -> int:
    out, lines = {}, ["# Résumé parser eval", "", "Run: `python -m eval.resume.score`. Real résumés and their labels stay in "
                      "`eval/resume/private/` (gitignored); only these aggregate numbers are committed.", ""]
    lines += ["| Set | Files | Section F1 | Skills recall | Skills precision | Education exact |", "|---|---|---|---|---|---|"]
    for set_name, folder in SETS.items():
        res = score_set(folder)
        if res is None:
            lines.append(f"| {set_name} | not present | | | | |")
            continue
        out[set_name] = res
        lines.append(f"| {set_name} | {res['files']} | {res['section_f1']:.2f} | {res['skills_recall']:.2f} | "
                     f"{res['skills_precision']:.2f} | {res['education_accuracy']:.2f} |")
    fit = score_fit(SETS["real"])
    lines += ["", "Targets: section F1 ≥ 0.9, skills recall ≥ 0.85, fit Spearman ≥ 0.6.", ""]
    if not fit or not fit.get("pairs"):
        lines.append("Fit vs your ratings: **not measured yet**. Rate the pairs in `eval/resume/private/fit_ratings.csv`.")
    else:
        sp = fit["fit_spearman"]
        lines.append(f"Fit vs your ratings: Spearman **{sp:.2f}** on {fit['pairs']} pairs." if sp is not None
                     else f"Fit vs your ratings: not computable ({fit['pairs']} pairs, or no variation).")
    lines += ["", "**Read these numbers with care.**",
              "- Real set: 3 older résumés of one person, from one template family. The labels were written by Claude "
              "Code before the parser existed and have not been checked by the owner.",
              "- The skills vocabulary (`app/resume.py`) was written *after* reading those résumés, so skills recall on "
              "them is optimistic. A résumé the parser has never seen is the fair test.",
              "- Synthetic set: 2 fictional résumés written together with their labels; they test edge cases (split "
              "name, dates column, DOCX, other heading names), not accuracy in general."]
    (HERE / "results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if SETS["real"].exists():
        (SETS["real"] / "results_private.json").write_text(json.dumps(out | {"fit": fit}, indent=2, default=str),
                                                           encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
