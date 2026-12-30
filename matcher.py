"""Interpretable, deterministic ranking for opposite-type item reports."""
import re
from datetime import date

STOP = set("a an the and or is was were in on at near to of with my i it found lost".split())

def tokens(value):
    return set(re.findall(r"[a-z0-9]+", value.lower())) - STOP

def similarity(a, b):
    x, y = tokens(a), tokens(b)
    return len(x & y) / len(x | y) if x and y else 0.0

def rank(source, candidates, limit=5):
    results = []
    for item in candidates:
        if item["id"] == source["id"] or item["kind"] == source["kind"] or item["status"] != "open":
            continue
        if item["category"] != source["category"]:
            continue
        # Found reports must not predate lost reports.
        lost, found = (source, item) if source["kind"] == "lost" else (item, source)
        days = (date.fromisoformat(found["event_date"]) - date.fromisoformat(lost["event_date"])).days
        if days < 0 or days > 30:
            continue
        title = similarity(source["title"], item["title"])
        desc = similarity(source["description"], item["description"])
        location = similarity(source["location"], item["location"])
        score = round(100 * (0.30 + 0.30 * title + 0.15 * desc + 0.15 * location + 0.10 * (1 - days / 30)))
        reasons = ["Same category"]
        if title: reasons.append("Shared title keywords")
        if desc: reasons.append("Shared description keywords")
        if location: reasons.append("Similar location")
        if days <= 3: reasons.append("Within 3 days")
        results.append({"item": item, "score": score, "reasons": reasons})
    return sorted(results, key=lambda result: (-result["score"], -result["item"]["id"]))[:limit]
