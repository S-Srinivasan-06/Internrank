"""Hard eligibility rules. Applied before ranking; relevance can never override a failed check.

Each check returns pass / fail / unknown with the evidence it used.
  any fail     -> rejected
  any unknown  -> needs_verification
  all pass     -> match
"""
from . import config


def _c(rule, result, detail, evidence=None):
    return {"rule": rule, "result": result, "detail": detail, "evidence": evidence}


# Answers you give in the detail view. Fact-level answers (stipend amount, work mode, country)
# feed the rules; result-level answers settle one check. Both are labelled "Set by you".
FACT_RULES = {"Stipend", "Work mode", "Location"}
RESULT_RULES = {"Paid", "Off-campus", "Work from India", "Summer 2027", "Visa / work permit", "Open"}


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


def evaluate(f: dict, overrides: dict | None = None) -> dict:
    ov = overrides or {}
    f = apply_overrides(f, ov)
    checks = []
    pay, loc, start, visa, opening = f["pay"], f["location"], f["start"], f["visa"], f["opening"]
    floor = config.FLOOR_RESEARCH if f["role_type"] == "research" else config.FLOOR_ENGINEERING
    floor_txt = f"₹{floor:,}/month floor ({f['role_type']})"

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
                         f"Guaranteed ≈ ₹{pay['monthly_inr']:,}/month vs {floor_txt}.", pay["evidence"]))
    elif pay["status"] == "upto_only" and _ceiling_monthly(pay) is not None and _ceiling_monthly(pay) < floor:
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
        s = start["summer_2027"]
        checks.append(_c("Summer 2027", {True: "pass", False: "fail", None: "unknown"}[s],
                         {True: "Starts in summer 2027.", False: "In-person role that does not start in summer 2027.",
                          None: "In-person role; start date not stated."}[s], start["evidence"]))
        if country and country != "IN":
            v = visa["support"]
            checks.append(_c("Visa / work permit", {True: "pass", False: "fail", None: "unknown"}[v],
                             {True: "Visa or work-permit support stated.", False: "No visa or work-permit support.",
                              None: "Overseas role; visa support not stated."}[v], visa["evidence"]))
        elif country is None:
            checks.append(_c("Location", "unknown", "In-person role; country not stated."))
    else:
        checks.append(_c("Work mode", "unknown", "Remote or in-person is not stated."))

    # 4. Still open
    o = opening["open"]
    detail = (f"Deadline {_fmt(opening['deadline'])}." if o else
              "Closed or past its deadline." if o is False else "Deadline or opening status not stated.")
    checks.append(_c("Open", {True: "pass", False: "fail", None: "unknown"}[o], detail, opening["evidence"]))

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
    results = {c["result"] for c in checks}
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
