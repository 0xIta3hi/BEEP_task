"""Tiny job feed for freshers. Read data/jobs.json, clean it, and filter it."""
from datetime import datetime, timezone
import json
import re
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

CITY_ALIASES = {"bangalore": "Bengaluru", "gurgaon": "Gurugram", "delhi": "New Delhi", "navi mumbai": "Mumbai"}
TRACKING_PARAMS = {"ref", "fbclid", "gclid"}
DEFAULT_DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "jobs.json"
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def _sanitize_text(value):
    if not isinstance(value, str):
        return ""
    return _CONTROL_CHARS_RE.sub("", value).strip()


def _norm_text(text):
    if not isinstance(text, str):
        return ""
    return " ".join(text.strip().split()).lower()


def _clean_url(url):
    if not isinstance(url, str) or not url.strip():
        return ""
    parts = urlsplit(url.strip())
    query_items = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in TRACKING_PARAMS
    ]
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path, urlencode(query_items), parts.fragment))


def load(path=None):
    target = DEFAULT_DATA_PATH if path is None else Path(path)
    with open(target, encoding="utf-8") as f:
        return json.load(f)


def normalize_city(city):
    if not isinstance(city, str):
        return ""
    c = " ".join(_sanitize_text(city).split())
    if not c:
        return ""
    return CITY_ALIASES.get(c.lower(), c.title())


def min_years(experience):
    """Smallest number of years a post accepts. 'Fresher'/'Internship' = 0."""
    if not isinstance(experience, str):
        return None
    e = experience.lower()
    if "fresher" in e or "intern" in e:
        return 0
    nums = [int(n) for n in re.findall(r"\d+", e)]
    return min(nums) if nums else None


def is_fresher(job):
    """A post is for freshers if it accepts 0 or 1 years."""
    if not isinstance(job, dict):
        return False
    y = min_years(job.get("experience"))
    return y is not None and y <= 1


def dedupe(jobs):
    """Remove the same post listed twice (same company + title + city + clean URL)."""
    if not jobs:
        return []
    seen, out = set(), []
    for j in jobs:
        if not isinstance(j, dict):
            continue
        k = (
            _norm_text(j.get("company")),
            _norm_text(j.get("title")),
            normalize_city(j.get("city")).lower(),
            _clean_url(j.get("url")),
        )
        if k not in seen:
            seen.add(k)
            out.append(j)
    return out


def fresher_feed(jobs):
    return [dict(j, city=normalize_city(j.get("city"))) for j in dedupe(jobs) if is_fresher(j)]


def _posted_on_sort_key(job):
    raw = job.get("posted_on")
    if not isinstance(raw, str):
        return (0, datetime.min, "")
    cleaned = raw.strip()
    if not cleaned:
        return (0, datetime.min, "")
    try:
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return (2, dt, cleaned)
    except ValueError:
        return (1, datetime.min, cleaned)


def search(jobs, city=None, role_contains=None, fresher_only=True):
    """Search jobs by city, title substring, and entry-level experience, sorted newest first."""
    if not jobs:
        return []

    if city is not None and not isinstance(city, str):
        raise ValueError("city must be a string")
    if role_contains is not None and not isinstance(role_contains, str):
        raise ValueError("role_contains must be a string")

    clean_city = _sanitize_text(city)
    target_city = normalize_city(clean_city) if clean_city else None

    clean_role = _sanitize_text(role_contains)
    target_role = clean_role.lower() if clean_role else None

    results = []
    for job in jobs:
        if not isinstance(job, dict):
            continue

        if target_city is not None:
            job_city = job.get("city")
            if not isinstance(job_city, str) or normalize_city(job_city) != target_city:
                continue

        if target_role is not None:
            title = job.get("title")
            if not isinstance(title, str) or target_role not in _sanitize_text(title).lower():
                continue

        if fresher_only:
            years = min_years(job.get("experience"))
            if years != 0:
                continue

        results.append(dict(job))

    results.sort(key=_posted_on_sort_key, reverse=True)
    return results
