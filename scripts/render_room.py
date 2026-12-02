#!/usr/bin/env python3
"""Render a small, pixel-art room header for the profile README."""

from __future__ import annotations

import argparse
import html
import json
import os
import urllib.request
from urllib.parse import quote
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


NWS_URL = "https://api.weather.gov/stations/KSNA/observations/latest"
OPEN_METEO_URL = (
    "https://api.open-meteo.com/v1/forecast?latitude=33.66&longitude=-117.99"
    "&current=temperature_2m,weather_code,is_day&temperature_unit=fahrenheit"
)
REPOS_URL = "https://api.github.com/users/keenanfrancisco/repos?per_page=100&type=owner"


def fetch_json(url: str, headers: dict[str, str] | None = None):
    """Fetch and decode one JSON endpoint, raising errors for the caller to handle."""
    request = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.loads(response.read().decode("utf-8"))


def weather_kind(code: int) -> str:
    """Map WMO weather codes to the room's five weather styles."""
    if code == 0:
        return "clear"
    if code in (45, 48):
        return "fog"
    if code in (95, 96, 99):
        return "storm"
    if code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82):
        return "rain"
    return "cloudy"


def nws_weather(data: dict) -> dict | None:
    properties = data["properties"]
    celsius = properties["temperature"]["value"]
    if celsius is None:
        return None
    description = str(properties.get("textDescription") or "").lower()
    if "thunder" in description:
        kind = "storm"
    elif any(word in description for word in ("rain", "drizzle", "shower")):
        kind = "rain"
    elif any(word in description for word in ("fog", "haze", "mist", "smoke")):
        kind = "fog"
    elif any(word in description for word in ("cloud", "overcast")):
        kind = "cloudy"
    else:
        kind = "clear"
    return {
        "temperature": round(float(celsius) * 9 / 5 + 32),
        "kind": kind,
        "is_day": "/day/" in str(properties.get("icon") or ""),
    }


def open_meteo_weather(data: dict) -> dict:
    current = data.get("current", data)
    return {
        "temperature": round(float(current["temperature_2m"])),
        "kind": weather_kind(int(current["weather_code"])),
        "is_day": bool(int(current["is_day"])),
    }


def gather_weather(fixture: dict | None = None) -> dict:
    try:
        nws_data = fixture["nws"] if fixture is not None else fetch_json(
            NWS_URL, headers={"User-Agent": "keenanfrancisco-profile-room"}
        )
        current = nws_weather(nws_data)
        if current is not None:
            return current
    except Exception:
        pass
    try:
        open_meteo_data = fixture["open_meteo"] if fixture is not None else fetch_json(OPEN_METEO_URL)
        return open_meteo_weather(open_meteo_data)
    except Exception:
        return {"temperature": None, "kind": "clear", "is_day": False}


SCREEN_CHARS = 34  # 10px monospace from x=304 stays clear of the cursor at x=548


def shorten_message(message: str, limit: int = SCREEN_CHARS) -> str:
    first_line = str(message).splitlines()[0] if str(message).splitlines() else ""
    if len(first_line) > limit:
        return first_line[: limit - 1] + "…"
    return first_line


def gather_commits(repos: list, commit_map: dict | None = None,
                   headers: dict[str, str] | None = None) -> list[str]:
    dated_messages = []
    for repo in repos if isinstance(repos, list) else []:
        try:
            name = str(repo["name"])
            if repo.get("fork") or repo.get("private") or name.lower() in ("job-board", "keenanfrancisco"):
                continue
            if commit_map is None:
                url = f"https://api.github.com/repos/keenanfrancisco/{quote(name, safe='')}/commits?per_page=3"
                rows = fetch_json(url, headers=headers)
            else:
                rows = commit_map.get(name, [])
            for item in rows[:3]:
                commit = item["commit"]
                date = datetime.fromisoformat(commit["committer"]["date"].replace("Z", "+00:00"))
                if date.tzinfo is None:
                    date = date.replace(tzinfo=timezone.utc)
                message = str(commit.get("message") or "").splitlines()[0]
                dated_messages.append((date, shorten_message(f"{name} > {message}")))
        except Exception:
            continue
    dated_messages.sort(key=lambda item: item[0], reverse=True)
    return [message for _, message in dated_messages[:3]]


def gather_languages(repos: list | None = None, headers: dict[str, str] | None = None) -> list[str]:
    try:
        rows = repos if repos is not None else fetch_json(REPOS_URL, headers=headers)
        names = [
            str(repo["language"])
            for repo in rows
            if not repo.get("fork") and not repo.get("private") and repo.get("language")
        ]
        return [language for language, _ in Counter(names).most_common(6)]
    except Exception:
        return []


def get_inputs(fixture: dict | None = None) -> tuple[dict, list[str], list[str]]:
    if fixture is not None:
        weather = gather_weather(fixture.get("weather", {}))
        repos = fixture.get("repos", [])
        commits = gather_commits(repos, fixture.get("commits", {}))
        languages = gather_languages(repos)
        return weather, commits, languages

    headers = {"Accept": "application/vnd.github+json", "User-Agent": "keenanfrancisco-room"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
    weather = gather_weather()
    try:
        repos = fetch_json(REPOS_URL, headers=headers)
    except Exception:
        repos = []
    commits = gather_commits(repos, headers=headers)
    languages = gather_languages(repos)
    return weather, commits, languages


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def rect(x: int, y: int, w: int, h: int, fill: str, extra: str = "") -> str:
    # Snap every painted rectangle to a six-pixel grid, including tiny highlights.
    snap = lambda value: int(round(value / 6)) * 6
    x, y, w, h = snap(x), snap(y), max(6, snap(w)), max(6, snap(h))
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{fill}" {extra}/>'


def detail_rect(x: int, y: int, w: int, h: int, fill: str) -> str:
    """Draw a thin pixel-grid detail with a two-pixel stroke on grid-aligned origins."""
    snap = lambda value: int(round(value / 6)) * 6
    return f'<rect x="{snap(x)}" y="{snap(y)}" width="{w}" height="{h}" fill="{fill}"/>'


def text(x: int, y: int, value: object, size: int = 12, fill: str = "#dbe7f5", extra: str = "") -> str:
    return (f'<text x="{x}" y="{y}" font-family="ui-monospace, Menlo, Consolas, monospace" '
            f'font-size="{size}px" fill="{fill}" {extra}>{esc(value)}</text>')


def draw_background() -> str:
    return "".join([
        rect(0, 0, 840, 360, "#111a2d"),
        rect(0, 0, 840, 16, "#17233b"),
        rect(0, 16, 840, 8, "#1d2a45"),
        rect(0, 248, 840, 8, "#273148"),
        rect(0, 256, 840, 104, "#76503a"),
        rect(0, 264, 840, 8, "#8b6143"),
        *[rect(x, 280, 840 - x, 4, "#684630") for x in range(0, 840, 120)],
        *[rect(x, 256, 4, 104, "#63442f") for x in range(56, 840, 120)],
    ])


def draw_window(weather: dict) -> str:
    is_day, kind = weather["is_day"], weather["kind"]
    sky = {"clear": "#69b6d2", "cloudy": "#718da8", "fog": "#9aa9b3", "rain": "#536d89", "storm": "#35445f"}[kind]
    if not is_day:
        sky = {"clear": "#182d54", "cloudy": "#263950", "fog": "#495765", "rain": "#1f304a", "storm": "#171f36"}[kind]
    parts = [rect(32, 40, 224, 144, "#070d18"), rect(40, 48, 208, 128, "#c9a66d"), rect(48, 56, 192, 112, sky)]
    parts += [rect(48, 120, 192, 48, "#236b83"), rect(48, 136, 192, 32, "#164e70"), rect(48, 120, 192, 4, "#d5ded5")]
    if kind == "clear":
        parts += [rect(184, 72, 24, 24, "#ffd36d" if is_day else "#e3e8da")]
        if not is_day:
            parts += [rect(88, 72, 4, 4, "#e5e9df"), rect(136, 88, 4, 4, "#e5e9df"), rect(224, 64, 4, 4, "#e5e9df")]
    if kind == "cloudy":
        parts += [rect(72, 80, 48, 16, "#d1d8d9"), rect(88, 72, 32, 24, "#d1d8d9"), rect(160, 96, 56, 16, "#c3cdd1")]
    if kind == "fog":
        parts += [rect(48, 88, 192, 8, "#c3d0d1"), rect(48, 104, 192, 8, "#d0d8d5"), rect(48, 144, 192, 8, "#a8c0c1")]
    if kind in ("rain", "storm"):
        rain = ''.join(rect(x, 72 + (i % 3) * 12, 4, 16, "#a7ccdc") for i, x in enumerate(range(64, 232, 16)))
        parts += [f'<g class="rain">{rain}</g>']
        if kind == "storm":
            parts += [rect(144, 88, 8, 20, "#ffe28a"), rect(136, 104, 16, 8, "#ffe28a"), rect(144, 112, 8, 12, "#ffe28a")]
    parts += [rect(128, 48, 8, 128, "#c9a66d"), rect(40, 104, 208, 8, "#c9a66d"), rect(32, 184, 224, 8, "#d9bb83")]
    parts += [rect(88, 200, 112, 24, "#304359"), rect(96, 204, 96, 16, "#172638")]
    temperature = "--" if weather["temperature"] is None else weather["temperature"]
    parts += [text(104, 216, f"HB {temperature}°F", 11, "#f5d98a", 'letter-spacing="0.2px"')]
    return "".join(parts)


def draw_nameplate() -> str:
    return "".join([rect(304, 40, 232, 32, "#c9b98f"), rect(312, 48, 216, 16, "#e4d7b3"),
                    text(322, 60, "KEENAN FRANCISCO", 13, "#27334a", 'font-weight="700" letter-spacing="0.4px"')])


def draw_clock() -> str:
    return "".join([rect(568, 32, 48, 48, "#070d18"), rect(576, 40, 32, 32, "#d6c99f"),
                    rect(588, 46, 4, 16, "#35435a"), rect(588, 58, 12, 4, "#35435a")])


def draw_desk(commits: list[str]) -> str:
    messages = commits[:3] if commits else ["shipping quietly"]
    loop_distance = 96
    line_nodes = [text(304, 114 + i * 18, message, 10, "#82efab")
                  for i, message in enumerate(messages)]
    line_nodes += [text(304, 114 + loop_distance + i * 18, message, 10, "#82efab")
                   for i, message in enumerate(messages)]
    lines = ''.join(line_nodes)
    screen = (rect(288, 80, 288, 96, "#080e18") + rect(296, 88, 272, 80, "#142426") +
              f'<defs><clipPath id="monitor-clip">{rect(296, 88, 272, 80, "#fff")}</clipPath></defs>' +
              f'<g clip-path="url(#monitor-clip)"><g class="commit-scroll">{lines}</g></g>' +
              rect(548, 144, 8, 12, "#82efab", 'class="cursor"'))
    mug = "".join([rect(604, 200, 32, 28, "#c7d2d0"), rect(636, 204, 12, 16, "#c7d2d0"), rect(612, 204, 16, 16, "#724a37")])
    return "".join([
        rect(272, 176, 328, 8, "#39475b"), rect(408, 184, 48, 48, "#687386"),
        rect(376, 232, 112, 8, "#9b704a"), rect(208, 240, 472, 16, "#966b48"),
        rect(216, 256, 456, 8, "#68472f"), screen,
        rect(408, 176, 48, 8, "#8993a2"), mug,
        rect(320, 196, 48, 4, "#d7b37a"), rect(328, 204, 32, 4, "#d7b37a"),
    ])


def draw_shelf(languages: list[str]) -> str:
    colors = ["#4b9cdb", "#e1b44d", "#7ac879", "#b87adb", "#dd745f", "#52c4b1"]
    muted = ["#667080", "#806957", "#6e746c", "#756854"]
    parts = [rect(624, 112, 192, 12, "#a1714b"), rect(632, 124, 176, 8, "#694831")]
    books = [(colors[index], 42 + (index % 3) * 6) for index, _ in enumerate(languages[:6])]
    while len(books) < 5:
        index = len(books)
        books.append((muted[index % len(muted)], 36 + (index % 3) * 6))
    for index, (color, height) in enumerate(books):
        x = 640 + index * 22
        top = 114 - height
        parts += [rect(x, top, 16, height, color), rect(x + 4, top + 6, 8, 4, "#e5d3a4")]
    # Larger upright rocket model at the shelf's right end.
    parts += [rect(792, 42, 8, 8, "#141a26"), rect(786, 48, 20, 8, "#141a26"),
              rect(780, 54, 32, 12, "#141a26"), rect(786, 66, 20, 48, "#e7e9e5"),
              rect(774, 90, 12, 24, "#e7e9e5"), rect(806, 90, 12, 24, "#e7e9e5"),
              rect(792, 76, 8, 8, "#5bb9d2"), rect(780, 96, 6, 8, "#d95f59"),
              rect(806, 96, 6, 8, "#d95f59")]
    return "".join(parts)


def draw_wall_section() -> str:
    parts = [rect(712, 136, 112, 104, "#202b40"), rect(720, 136, 8, 104, "#9b704a"),
             rect(808, 136, 8, 104, "#9b704a"), rect(752, 136, 8, 104, "#805b3c"),
             rect(792, 136, 8, 104, "#805b3c"), rect(728, 160, 96, 8, "#398bc5"),
             rect(728, 192, 96, 8, "#cc5552"), rect(744, 152, 8, 24, "#398bc5"),
             rect(800, 184, 8, 24, "#cc5552")]
    # Small stepped bezel overlaps a stud; its dark screen carries a fine scan grid.
    parts += [rect(738, 168, 36, 6, "#080d16"), rect(732, 174, 48, 48, "#080d16"),
              rect(738, 222, 36, 6, "#080d16"), rect(750, 174, 12, 4, "#52616c"),
              rect(738, 180, 36, 36, "#11212c")]
    parts += [detail_rect(738, y, 36, 2, "#3e9ba7") for y in (186, 198, 210)]
    parts += [detail_rect(x, 180, 2, 36, "#3e9ba7") for x in (744, 756, 768)]
    parts += [rect(756, 198, 6, 6, "#f4d66f")]
    return "".join(parts)


def draw_plant() -> str:
    return "".join([rect(56, 224, 40, 8, "#815539"), rect(60, 232, 32, 16, "#a56f47"),
                    rect(68, 184, 8, 40, "#56845b"), rect(48, 192, 20, 12, "#70a76b"),
                    rect(76, 180, 20, 12, "#79b16e"), rect(56, 208, 16, 12, "#6b9a5e"),
                    rect(80, 200, 16, 12, "#5e945e")])


def draw_cat() -> str:
    return "".join([rect(112, 300, 96, 24, "#d0b694"), rect(128, 292, 64, 32, "#d0b694"),
                    rect(128, 284, 16, 16, "#d0b694"), rect(176, 284, 16, 16, "#d0b694"),
                    rect(144, 300, 8, 4, "#4a4551"), rect(168, 300, 8, 4, "#4a4551"),
                    rect(104, 308, 16, 8, "#d0b694"), rect(112, 316, 16, 8, "#d0b694")])


def render_svg(weather: dict, commits: list[str], languages: list[str], updated: str | None = None) -> str:
    stamp = updated or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    parts = [draw_background(), draw_window(weather), draw_nameplate(), draw_clock(), draw_shelf(languages),
             draw_wall_section(), draw_plant(), draw_desk(commits), draw_cat(),
             text(684, 348, f"updated {stamp}", 9, "#aebbd0")]
    return '''<svg xmlns="http://www.w3.org/2000/svg" width="840" height="360" viewBox="0 0 840 360" shape-rendering="crispEdges" role="img" aria-label="A pixel art home office in Huntington Beach">
<style>
@keyframes rain-fall { from { transform: translateY(-12px); } to { transform: translateY(12px); } }
@keyframes scroll-up { from { transform: translateY(0); } to { transform: translateY(-96px); } }
@keyframes cursor-blink { 0%, 49% { opacity: 1; } 50%, 100% { opacity: 0; } }
.rain { animation: rain-fall 1.2s linear infinite; }
.commit-scroll { animation: scroll-up 18s linear infinite; }
.cursor { animation: cursor-blink 1s steps(1) infinite; }
@media (prefers-reduced-motion: reduce) { .rain, .commit-scroll, .cursor { animation: none !important; } }
</style>''' + ''.join(parts) + '</svg>\n'


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, help="load weather, repos, and commits from JSON")
    parser.add_argument("--out", type=Path, default=Path("room.svg"), help="output SVG path")
    args = parser.parse_args()
    fixture = json.loads(args.fixture.read_text(encoding="utf-8")) if args.fixture else None
    weather, commits, languages = get_inputs(fixture)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render_svg(weather, commits, languages), encoding="utf-8")


if __name__ == "__main__":
    main()
