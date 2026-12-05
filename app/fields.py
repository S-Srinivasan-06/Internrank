"""The field of work a posting is in, read from its title: software, marketing, finance, design and so on. A title can
name more than one ("Data Science and ML Intern"); one that names none is "other". Used by the Field filter, its
counts, and the role tags on company cards."""
from __future__ import annotations

import re

# (id, label, title pattern); the order is the order of the filter list
FIELDS: list[tuple[str, str, str]] = [
    ("software", "Software engineering", r"software|developer|programm|\bswe\b|\bsde\b|back[- ]?end|front[- ]?end|full[- ]?stack|"
                                         r"\bweb\b|mobile|\bios\b|android|\bapi\b|platform|devops|\bsre\b|reliability|cloud|"
                                         r"infrastructure|distributed|systems? engineer|\bqa\b|test(ing)? engineer|automation engineer|"
                                         r"technical staff|forward deployed|\bfde\b|release engineer|new grad"),
    ("ai", "AI and machine learning", r"machine learning|\bml(ops)?\b|\bai\b|artificial intelligence|deep learning|\bllm|"
                                      r"language model|\bnlp\b|computer vision|perception|generative"),
    ("data", "Data and analytics", r"\bdata\b|analytics|analyst|business intelligence|\bbi\b|statistic"),
    ("research", "Research and science", r"research|scientist|\blab\b|physics|chemistry|biolog|neuroscien|mathemat|"
                                         r"applied science|fellow"),
    ("hardware", "Hardware and electronics", r"hardware|embedded|firmware|\bfpga\b|\basic\b|silicon|electr|circuit|\brf\b|"
                                             r"\bchip|semiconductor|robot|autonom|mechatronic|controls?\b|imaging|camera|"
                                             r"netzwerk|network engineer"),
    ("engineering", "Mechanical, civil and other engineering", r"mechanical|civil|manufactur|aerospace|propulsion|structur|"
                                                               r"thermal|chemical engineer|industrial engineer|process engineer|"
                                                               r"industrialization|flight test|vehicle"),
    ("security", "Security", r"secur|cyber|privacy|cryptograph|penetration"),
    ("product", "Product management", r"product (?:manag|intern|owner|strategy|analyst)|\bapm\b|program manag|project manag"),
    ("design", "Design and UX", r"design(?:er)?\b|\bux\b|\bui\b|user experience|graphic|illustrat|creative|art director|"
                                r"directeur.trice artistique|animation|video edit"),
    ("marketing", "Marketing and content", r"marketing|growth|content|social media|brand|\bseo\b|communications|\bpr\b|"
                                           r"public relations|copywrit|editor|journalis|writer|media|campaign|community"),
    ("sales", "Sales and business development", r"sales|business develop|account (?:exec|manag)|go-to-market|\bgtm\b|"
                                                r"partnership|customer success|commercial|revenue"),
    ("finance", "Finance, accounting and quant", r"financ|invest|banking|capital markets|\btax\b|audit|accounting|account(?:ant)?\b|"
                                                 r"controller|\brisk\b|econom|private equity|fund|treasury|quant|trad(?:ing|er)\b|"
                                                 r"actuar|wealth|credit|m&a|underwrit|surveillance|reconciliation|p&l|"
                                                 r"corporate access|transaction monitoring|money"),
    ("consulting", "Consulting and strategy", r"consult|strategy|strateg|business analyst|advisory|founder.s associate|"
                                              r"chief of staff|venture"),
    ("operations", "Operations and supply chain", r"operations|\bops\b|supply chain|logistics|procurement|sourcing|"
                                                  r"process improvement|workplace|facilities|planning|purchas|office|"
                                                  r"assistant|enablement|administrat"),
    ("people", "HR and recruiting", r"\bhr\b|human resources|recruit|talent|people (?:ops|team|partner)|personal"),
    ("legal", "Legal, policy and compliance", r"legal|counsel|law\b|policy|compliance|regulat|affairs|paralegal"),
    ("support", "IT and customer support", r"\bit\b|information technology|support|helpdesk|service desk|technical account|"
                                           r"solutions engineer|implementation|customer"),
    ("health", "Healthcare and life sciences", r"health|medical|clinical|pharma|biotech|life science|nurs|patient"),
    ("education", "Education and teaching", r"teach|tutor|education|curriculum|instructor|learning (?:design|experience)"),
]
OTHER = ("other", "Other")
LABEL = {k: label for k, label, _ in FIELDS} | {OTHER[0]: OTHER[1]}
IDS = tuple(LABEL)
_RX = [(k, re.compile(p, re.I)) for k, _, p in FIELDS]
_IT = re.compile(r"\bIT\b")          # "IT" in capitals; "it" is a word


def fields_of(title: str, role_type: str | None = None) -> list[str]:
    """Field ids for one title, most specific first; never empty."""
    t = title or ""
    found = [k for k, rx in _RX if (k != "support" and rx.search(t))
             or (k == "support" and (_IT.search(t) or re.search(r"information technology|helpdesk|service desk|"
                                                                  r"support|technical account|technical services|\btse\b|solutions (?:engineer|architect)|"
                                                                  r"implementation|customer (?:service|experience|support)", t, re.I)))]
    if role_type == "research" and "research" not in found and not found:
        found.append("research")
    return found[:3] or [OTHER[0]]


def of_item(item: dict) -> list[str]:
    """Cached on the item: the index's cards are shared by every search."""
    got = item.get("_fields")
    if got is None:
        got = fields_of(item.get("title") or "", (item.get("facts") or {}).get("role_type") or item.get("role_type"))
        try:
            item["_fields"] = got
        except TypeError:
            pass
    return got
