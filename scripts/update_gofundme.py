#!/usr/bin/env python3
"""Fetch the GoFundMe campaign page and update gofundme-config.js with the
current raised and goal amounts.

Run on a schedule by .github/workflows/update-gofundme.yml. Tries a couple
of ways to find the numbers on the page, since GoFundMe can change its
markup without notice: first the page's own embedded JSON data, then the
social-share description text as a fallback.
"""

import json
import re
import sys
from pathlib import Path

import requests

CAMPAIGN_URL = "https://www.gofundme.com/f/give-a-child-a-future-qrhcg"
CONFIG_PATH = Path(__file__).resolve().parent.parent / "gofundme-config.js"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

RAISED_KEYS = {"amountraised", "amount_raised", "totalraisedamount", "currentamount"}
GOAL_KEYS = {"goalamount", "goal_amount", "goal"}


def parse_amount(text):
    """Turn '4.9K', '4,900', '1356.0' etc. into a float."""
    text = text.strip().replace(",", "")
    if text.upper().endswith("K"):
        return float(text[:-1]) * 1000
    return float(text)


def extract_from_rendered_text(html):
    """GoFundMe server-renders the stat line directly into the page, e.g.
    "<span>€1,356</span> raised <span>of</span> €4.9K". This is the most
    reliable source since it's exactly what visitors see."""
    match = re.search(
        r"€\s*([\d.,]+K?)\s*</span>.*?raised.*?€\s*([\d.,]+K?)\s*</span>",
        html,
        re.DOTALL,
    )
    if not match:
        return None
    try:
        return parse_amount(match.group(1)), parse_amount(match.group(2))
    except ValueError:
        return None


def extract_from_embedded_json(html):
    """GoFundMe (a Next.js site) embeds its page data as JSON in a
    <script id="__NEXT_DATA__"> tag. Walk it looking for the raised/goal
    fields, whatever they're nested under."""
    match = re.search(
        r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.DOTALL
    )
    if not match:
        return None
    try:
        data = json.loads(match.group(1))
    except json.JSONDecodeError:
        return None

    found = {"raised": None, "goal": None}

    def walk(node):
        if found["raised"] is not None and found["goal"] is not None:
            return
        if isinstance(node, dict):
            for key, value in node.items():
                lower = key.lower()
                if (
                    found["raised"] is None
                    and lower in RAISED_KEYS
                    and isinstance(value, (int, float))
                ):
                    found["raised"] = float(value)
                if (
                    found["goal"] is None
                    and lower in GOAL_KEYS
                    and isinstance(value, (int, float))
                ):
                    found["goal"] = float(value)
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(data)
    if found["raised"] is not None and found["goal"] is not None:
        return found["raised"], found["goal"]
    return None


def extract_from_meta_description(html):
    """Fallback: GoFundMe's social-share text reads like
    "€1,356 raised of €4,900 goal", pulled from the og:description meta tag."""
    match = re.search(
        r'<meta[^>]+property="og:description"[^>]+content="([^"]+)"', html
    )
    if not match:
        return None
    text = match.group(1)
    found = re.search(
        r"[€$]\s*([\d.,]+K?)\s*raised[^€$]*[€$]\s*([\d.,]+K?)",
        text,
        re.IGNORECASE,
    )
    if not found:
        return None
    try:
        return parse_amount(found.group(1)), parse_amount(found.group(2))
    except ValueError:
        return None


def main():
    response = requests.get(CAMPAIGN_URL, headers=HEADERS, timeout=30)
    response.raise_for_status()
    html = response.text

    result = (
        extract_from_rendered_text(html)
        or extract_from_embedded_json(html)
        or extract_from_meta_description(html)
    )
    if result is None:
        if "--debug" in sys.argv:
            print(f"DEBUG: status={response.status_code}", file=sys.stderr)
            print(f"DEBUG: html length={len(html)}", file=sys.stderr)
            print(f"DEBUG: has __NEXT_DATA__={'__NEXT_DATA__' in html}", file=sys.stderr)
            print(f"DEBUG: has og:description={'og:description' in html}", file=sys.stderr)
            idx = html.lower().find("raised")
            print(f"DEBUG: first 'raised' context: {html[max(0,idx-150):idx+150]!r}", file=sys.stderr)
            idx2 = html.lower().find("goal")
            print(f"DEBUG: first 'goal' context: {html[max(0,idx2-150):idx2+150]!r}", file=sys.stderr)
        print(
            "Could not find the raised/goal amounts on the GoFundMe page. "
            "The page layout may have changed.",
            file=sys.stderr,
        )
        sys.exit(1)

    raised, goal = result
    raised = round(raised)
    goal = round(goal)

    config_text = CONFIG_PATH.read_text()
    new_text = re.sub(r"goal:\s*[\d.]+", f"goal: {goal}", config_text)
    new_text = re.sub(r"raised:\s*[\d.]+", f"raised: {raised}", new_text)

    if new_text == config_text:
        print(f"No change: raised={raised}, goal={goal}")
        return

    CONFIG_PATH.write_text(new_text)
    print(f"Updated: raised={raised}, goal={goal}")


if __name__ == "__main__":
    main()
