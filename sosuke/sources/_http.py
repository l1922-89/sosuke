from __future__ import annotations

import logging

import requests

log = logging.getLogger("sosuke.sources")
HEADERS = {"User-Agent": "Sosuke/0.1 (personal job search tool)"}


def get_json(url: str, params: dict | None = None, headers: dict | None = None, timeout: float = 20):
    """GET a URL and return parsed JSON, or None on any failure (logged)."""
    try:
        r = requests.get(url, params=params, headers={**HEADERS, **(headers or {})}, timeout=timeout)
        r.raise_for_status()
        return r.json()
    except (requests.RequestException, ValueError) as e:
        log.warning("fetch failed %s: %s", url, e)
        return None
