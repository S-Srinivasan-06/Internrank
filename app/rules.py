"""Eligibility checks. Each returns pass / fail / unknown with the evidence it used, and is always shown on the
listing. Which checks decide the status is up to your filters (app/filters.py); none are on by default.
  an active check fails      -> rejected ("filtered out")
  an active check is unknown -> needs_verification (or rejected in strict mode)
  otherwise                  -> match
evaluate(f) with no prefs keeps the original fixed rule set (every check active, the config floors).
"""
from . import config, facts


def _c(rule, result, detail, evidence=None):
    return {"rule": rule, "result": result, "detail": detail, "evidence": evidence}


# Answers you give in the detail view. Fact-level answers (stipend amount, work mode, country)
# feed the rules; result-level answers settle one check. Both are labelled "Set by you".
FACT_RULES = {"Stipend", "Work mode", "Location"}
RESULT_RULES = {"Paid", "Off-campus", "Work from India", "Summer start", "Visa / work permit", "Open", "Eligible batch"}


def apply_overrides(f: dict, ov: dict) -> dict:
    if not ov:
        return f
    f = {k: (dict(v) if isinstance(v, dict) else v) for k, v in f.items()}
    st = ov.get("Stipend")
    if st and st.get("monthly_inr") is not None:
        f["pay"] = {"status": "known", "monthly_inr": int(st["monthly_inr"]), "evidence": None, "by_user": True}
    if ov.get("Work mode", {}).get("mode") in ("remote", "onsite", "hybrid"):
        f["location"] = {**f["location"], "mode": ov["Work mode"]["mode"]}
    if ov.get("Location", {}).get("country"):
        f["location"] = {**f["location"], "country": ov["Location"]["country"]}
    return f


def evaluate(f: dict, overrides: dict | None = None, profile: dict | None = None, prefs: dict | None = None) -> dict:
    """profile: {"grad_year": 2028} from your résumé, if uploaded (adds the Eligible batch check).
    prefs: your filters. None = the original fixed rules (all checks active, config floors)."""
    from . import filters
    ov = overrides or {}
    f = apply_overrides(f, ov)
    checks = []
    pay, loc, start, visa, opening = f["pay"], f["location"], f["start"], f["visa"], f["opening"]
    if prefs is None:
        floor = config.FLOOR_RESEARCH if f["role_type"] == "research" else config.FLOOR_ENGINEERING
    else:
        p = filters.merge(prefs)
        floor = p["min_stipend_research"] if f["role_type"] == "research" else p["min_stipend_engineering"]
    floor_txt = f"₹{floor:,}/month floor ({f['role_type']})" if floor else "no minimum set"

    # 1. Paid, off-campus
    if pay["status"] == "unpaid":
        checks.append(_c("Paid", "fail", "Posting says the role is unpaid.", pay["evidence"]))
    if f["campus"]["on_campus"]:
        checks.append(_c("Off-campus", "fail", "Open only to on-campus or internal students.", f["campus"]["evidence"]))
    else:
        checks.append(_c("Off-campus", "pass", "No on-campus restriction found."))

    # 2. Stipend floor on guaranteed cash
    if pay["status"] == "known":
        ok = pay["monthly_inr"] >= floor
        checks.append(_c("Stipend", "pass" if ok else "fail",
                         f"Guaranteed ≈ ₹{pay['monthly_inr']:,}/month" + (f" vs {floor_txt}." if floor else "."),
                         pay["evidence"]))
    elif floor and pay["status"] == "upto_only" and _ceiling_monthly(pay) is not None and _ceiling_monthly(pay) < floor:
        checks.append(_c("Stipend", "fail", f"Even the 'up to' ceiling (≈ ₹{_ceiling_monthly(pay):,}/month) is below the {floor_txt}.", pay["evidence"]))
    elif pay["status"] == "upto_only":
        checks.append(_c("Stipend", "unknown", f"Only an 'up to' ceiling is stated; the guaranteed amount is unknown ({floor_txt}).", pay["evidence"]))
    elif pay["status"] != "unpaid":
        checks.append(_c("Stipend", "unknown", f"Pay amount or period not stated ({floor_txt}).", pay.get("evidence")))

    # 3. Location / India eligibility / timing / visa
    mode, allowed, country = loc["mode"], loc["remote_allowed"], loc["country"]
    if mode == "remote":
        if allowed is None:
            checks.append(_c("Work from India", "unknown", "Remote, but the posting does not say which countries are allowed."))
        elif "IN" in allowed or "*" in allowed:
            checks.append(_c("Work from India", "pass", "Remote and open to India.", loc["evidence"]))
        else:
            checks.append(_c("Work from India", "fail", f"Remote but restricted to {', '.join(allowed)}.", loc["evidence"]))
    elif mode in ("onsite", "hybrid"):
        year = filters.merge(prefs).get("summer_year") or facts.next_summer()
        s = facts.starts_summer(start, year)
        checks.append(_c("Summer start", {True: "pass", False: "fail", None: "unknown"}[s],
                         {True: f"Starts in summer {year}.", False: f"In-person role that does not start in summer {year}.",
                          None: f"In-person role; start date not stated (you want summer {year})."}[s], start["evidence"]))
        if country and country != "IN":
            v = visa["support"]
            checks.append(_c("Visa / work permit", {True: "pass", False: "fail", None: "unknown"}[v],
                             {True: "Visa or work-permit support stated.", False: "No visa or work-permit support.",
                              None: "Overseas role; visa support not stated."}[v], visa["evidence"]))
        elif country is None:
            checks.append(_c("Location", "unknown", "In-person role; country not stated."))
    else:
        checks.append(_c("Work mode", "unknown", "Remote or in-person is not stated."))

    # a posting that names a different summer is out, whatever its work mode
    wanted = filters.merge(prefs)["summer_year"] if prefs is not None else 0
    if wanted and mode not in ("onsite", "hybrid") and start.get("summer_years") and wanted not in start["summer_years"]:
        named = ", ".join(map(str, start["summer_years"]))
        checks.append(_c("Summer start", "fail", f"Posting is for summer {named}; you want summer {wanted}.", start["evidence"]))

    # 4. Still open
    o = opening["open"]
    detail = (f"Deadline {_fmt(opening['deadline'])}." if o else
              "Closed or past its deadline." if o is False else "Deadline or opening status not stated.")
    checks.append(_c("Open", {True: "pass", False: "fail", None: "unknown"}[o], detail, opening["evidence"]))

    # 5. Eligible batch: only when the posting names graduation years AND your résumé gives yours. When the posting
    #    says nothing, no check is added, so a listing never drops to "needs verification" just for this.
    batch, grad = f.get("batch") or {}, (profile or {}).get("grad_year")
    if grad and batch.get("years"):
        ok = grad in batch["years"]
        yrs = ", ".join(map(str, batch["years"]))
        checks.append(_c("Eligible batch", "pass" if ok else "fail",
                         f"Open to {yrs} graduates; your résumé says {grad}.", batch.get("evidence")))

    for c in checks:
        o = ov.get(c["rule"])
        if c["rule"] in RESULT_RULES and o and o.get("result") in ("pass", "fail"):
            c.update(result=o["result"], by_user=True, evidence=None,
                     detail="Set by you: " + ("meets this rule." if o["result"] == "pass" else "does not meet this rule."))
        elif c["rule"] == "Stipend" and f["pay"].get("by_user"):
            c.update(by_user=True, detail="Set by you: " + c["detail"])
        elif c["rule"] in ("Work mode", "Location") and c["rule"] in ov:
            c["by_user"] = True
        if f["pay"].get("structured") and c["rule"] == "Stipend":
            c["from_field"] = True
    active = None if prefs is None else filters.active_rules(prefs)
    strict = prefs is not None and filters.merge(prefs)["strict"]
    if prefs is not None and filters.merge(prefs)["pay_stated_only"]:
        for c in checks:
            if c["rule"] == "Stipend" and c["result"] == "unknown" and not c.get("by_user"):
                c.update(result="fail", detail=c["detail"] + " Hidden by your 'pay stated' filter.")
    for c in checks:
        c["active"] = active is None or c["rule"] in active
    results = {c["result"] for c in checks if c["active"]}
    if strict and "unknown" in results:
        results.add("fail")
    status = "rejected" if "fail" in results else "needs_verification" if "unknown" in results else "match"
    return {"status": status, "checks": checks}


def _ceiling_monthly(pay: dict):
    per = {"month": 1, "hour": 160, "week": 4.33, "year": 1 / 12}.get(pay.get("period"))
    if per is None or pay.get("ceiling") is None:
        return None
    return round(pay["ceiling"] * per * config.INR_PER[pay["currency"]])


def _fmt(iso):
    from datetime import date
    d = date.fromisoformat(iso)
    return f"{d.day} {d.strftime('%b %Y')}"
