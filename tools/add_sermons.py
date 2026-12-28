"""Add new sermons from the church's YouTube channel to js/sermons.js.

Runs daily from .github/workflows/add-sermons.yml. To preview without saving:
    python3 tools/add_sermons.py --dry-run

New sermons go in the first (current) series. A video is skipped if its ID or
its sermon date is already in js/sermons.js. To keep a sermon off the site,
comment out its block instead of deleting it, so it isn't added again.

Exits 1 if the feed can't be read or a sermon's title or date can't be worked
out. Any sermons it could read are still saved.
"""

import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from pathlib import Path

CHANNEL_ID = "UCXzLHmHEJL8LeFEvnxGar7A"  # youtube.com/@TheWoodsFMC
FEED_URL = f"https://www.youtube.com/feeds/videos.xml?channel_id={CHANNEL_ID}"
SERMONS = Path(__file__).resolve().parent.parent / "js" / "sermons.js"

NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}
DATE = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})\b")
QUOTED = re.compile(r'["“”](.+)["“”]')
FIRST_LIST = re.compile(r"^    sermons: \[\n", re.M)


def fetch_feed():
    """Uses curl because Python on a Mac often has no root certificates installed.

    YouTube's feed sometimes fails briefly, so curl tries a few times.
    """
    command = ["curl", "-fsSL", "--max-time", "15", "--retry", "4", "--retry-delay", "5", "--retry-all-errors", FEED_URL]
    result = subprocess.run(command, capture_output=True)
    if result.returncode:
        raise SystemExit(f"::error::Couldn't read the YouTube feed: {result.stderr.decode().strip()}")
    return result.stdout


def read_videos(xml):
    """Return (id, title, upload date) for each video, oldest first."""
    videos = []
    for entry in ET.fromstring(xml).findall("a:entry", NS):
        link = entry.find("a:link", NS)
        if link is not None and "/shorts/" in link.get("href", ""):
            continue
        uploaded = datetime.fromisoformat(entry.findtext("a:published", namespaces=NS)).date()
        videos.append((entry.findtext("yt:videoId", namespaces=NS), entry.findtext("a:title", namespaces=NS), uploaded))
    return sorted(videos, key=lambda video: video[2])


def to_date(match):
    month, day, year = (int(part) for part in match.groups())
    return date(year + 2000 if year < 100 else year, month, day)


def parse_title(raw, uploaded):
    """'Sunday Sermon "Good News" 12/13/26' -> ("Good News", date(2026, 12, 13))"""
    found = DATE.search(raw)
    if not found:
        raise ValueError("no date in the title")
    preached = to_date(found)
    # Catches typos such as last year's date in January.
    if not timedelta(days=-2) <= uploaded - preached <= timedelta(days=60):
        raise ValueError(f"date {found[0]} doesn't fit the upload date {uploaded}")

    quoted = QUOTED.search(raw)
    if quoted:
        title = quoted[1]
    else:
        # 'Sunday Sermon Advent Mission: Christ Our Hope 11/29/2026' -> 'Christ Our Hope'
        title = DATE.sub("", raw)
        title = re.sub(r"^\s*sunday\s+sermon\b", "", title, flags=re.I)
        title = title.split(": ", 1)[-1]
    title = " ".join(title.split()).strip(" -–—|:,")
    if not title:
        raise ValueError("no sermon title found")
    return title, preached


def sermon_block(video_id, title, preached):
    return (
        "      {\n"
        f"        title: {json.dumps(title, ensure_ascii=False)},\n"
        f'        date: "{preached.month}/{preached.day}/{preached.year}",\n'
        '        scripture: "",\n'
        '        summary: "",\n'
        f'        video: "https://www.youtube.com/embed/{video_id}",\n'
        "      },\n"
    )


def update(source, videos):
    """Return the new file text, the lines added and any problems."""
    added, problems = [], []
    for video_id, raw, uploaded in videos:
        if "sermon" not in raw.lower() or video_id in source:
            continue
        try:
            title, preached = parse_title(raw, uploaded)
        except ValueError as error:
            problems.append(f"{raw} (https://youtu.be/{video_id}): {error}")
            continue
        if preached in {to_date(match) for match in DATE.finditer(source)}:
            print(f"Skipped, that date is already on the site: {raw}")
            continue
        spot = FIRST_LIST.search(source)
        if not spot:
            raise SystemExit("Couldn't find the first series in js/sermons.js")
        source = source[: spot.end()] + sermon_block(video_id, title, preached) + source[spot.end() :]
        added.append(f"{title} ({preached})")
    return source, added, problems


def main():
    source = SERMONS.read_text(encoding="utf-8")
    new_source, added, problems = update(source, read_videos(fetch_feed()))
    for line in added:
        print(f"Added: {line}")
    if not added:
        print("No new sermons.")
    if added and "--dry-run" not in sys.argv:
        SERMONS.write_text(new_source, encoding="utf-8")
    for line in problems:
        print(f"::error::Add this sermon by hand: {line}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
