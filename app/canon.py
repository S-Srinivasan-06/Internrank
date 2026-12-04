"""Canonical application URLs and source classification."""
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

from . import config

TRACKING_PREFIXES = ("utm_", "gh_src", "ref", "source", "src", "trk", "fbclid", "gclid", "lever-source")


def host_of(url: str) -> str:
    h = urlsplit(url).netloc.lower().split("@")[-1].split(":")[0]
    return h[4:] if h.startswith("www.") else h


def canonical_url(url: str) -> str:
    """Same posting, same key: lowercase host, no www, no tracking params, fragment or trailing slash."""
    p = urlsplit(url.strip())
    query = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=False)
             if not k.lower().startswith(TRACKING_PREFIXES)]
    path = p.path.rstrip("/") or "/"
    return urlunsplit(("https", host_of(url), path, urlencode(sorted(query)), ""))


def _matches(host: str, domains) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def source_type(url: str) -> str:
    """direct | ats | university | aggregator"""
    h = host_of(url)
    if _matches(h, config.AGGREGATORS):
        return "aggregator"
    if _matches(h, config.EMPLOYER_ATS):
        return "ats"
    if h.endswith(".edu") or ".ac." in h or h.endswith(".edu.in") or "ethz.ch" in h or h.endswith(".ac.uk"):
        return "university"
    return "direct"


SOURCE_RANK = {"direct": 0, "ats": 0, "university": 0, "aggregator": 1}
