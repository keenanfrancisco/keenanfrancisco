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
        rect(0, 0, 840, 440, "#111a2d"),
        *[rect(x, 32, 4, 312, "#131e32") for x in range(24, 840, 96)],
        rect(0, 0, 840, 16, "#17233b"),
        rect(0, 16, 840, 8, "#1d2a45"),
        rect(0, 344, 840, 8, "#1a2335"),
        rect(0, 352, 840, 88, "#76503a"),
        rect(0, 360, 840, 8, "#8b6143"),
        *[rect(x, 388, 840 - x, 4, "#684630") for x in range(0, 840, 120)],
        *[rect(x, 352, 4, 88, "#63442f") for x in range(56, 840, 120)],
        *[detail_rect(x, y, 36, 2, "#815b40")
          for y in (382, 412, 432) for x in range((y // 12 % 2) * 42, 840, 168)],
    ])


def draw_lighting(weather: dict) -> str:
    gradients = ''.join([
        '<defs>',
        '<radialGradient id="monitor-glow"><stop stop-color="#66e49a" stop-opacity=".14"/>'
        '<stop offset="1" stop-color="#66e49a" stop-opacity="0"/></radialGradient>',
        '<radialGradient id="lamp-glow"><stop stop-color="#ffd780" stop-opacity=".12"/>'
        '<stop offset="1" stop-color="#ffd780" stop-opacity="0"/></radialGradient>',
        '<radialGradient id="monitor-desk-glow"><stop stop-color="#66e49a" stop-opacity=".12"/>'
        '<stop offset="1" stop-color="#66e49a" stop-opacity="0"/></radialGradient>',
        '</defs>',
    ])
    return ''.join([
        gradients,
        '<rect x="252" y="64" width="360" height="280" fill="url(#monitor-glow)"/>',
        '<rect x="286" y="264" width="132" height="80" fill="url(#lamp-glow)"/>',
    ])


def draw_floor_light(weather: dict) -> str:
    kind, is_day = weather["kind"], weather["is_day"]
    color = "#a9d6e8" if not is_day else "#f0d59b"
    opacity = {"clear": 0.18, "cloudy": 0.13, "fog": 0.10, "rain": 0.09, "storm": 0.07}[kind]
    steps = ''.join(rect(x, y, 84, 18, color)
                    for x, y in ((78, 354), (96, 372), (114, 390), (132, 408)))
    return f'<g class="floor-light" opacity="{opacity:.3f}">{steps}</g>'


def draw_window(weather: dict) -> str:
    is_day, kind = weather["is_day"], weather["kind"]
    sky = {"clear": "#69b6d2", "cloudy": "#718da8", "fog": "#9aa9b3", "rain": "#536d89", "storm": "#35445f"}[kind]
    if not is_day:
        sky = {"clear": "#182d54", "cloudy": "#263950", "fog": "#495765", "rain": "#1f304a", "storm": "#171f36"}[kind]
    parts = [rect(32, 56, 224, 176, "#070d18", 'class="window-frame"'), rect(40, 64, 208, 160, "#c9a66d"),
             rect(48, 72, 192, 144, sky)]
    parts += [rect(48, 144, 192, 72, "#236b83"), rect(48, 174, 192, 42, "#164e70"),
              rect(48, 144, 192, 4, "#d5ded5")]
    if kind == "clear":
        parts += [rect(184, 84, 24, 24, "#ffd36d" if is_day else "#e3e8da")]
        if not is_day:
            parts += [rect(88, 84, 4, 4, "#e5e9df"), rect(136, 100, 4, 4, "#e5e9df"), rect(224, 76, 4, 4, "#e5e9df")]
    if kind == "cloudy":
        parts += [rect(72, 92, 48, 16, "#d1d8d9"), rect(88, 84, 32, 24, "#d1d8d9"), rect(160, 108, 56, 16, "#c3cdd1")]
    if kind == "fog":
        parts += [rect(48, 88, 192, 8, "#c3d0d1"), rect(48, 112, 192, 8, "#d0d8d5"), rect(48, 126, 192, 8, "#a8c0c1")]
    if kind in ("rain", "storm"):
        rain = ''.join(rect(x, 78 + (i % 3) * 16, 4, 14, "#a7ccdc") for i, x in enumerate(range(64, 232, 16)))
        parts += [f'<g class="rain">{rain}</g>']
        if kind == "storm":
            parts += [rect(144, 92, 8, 20, "#ffe28a"), rect(136, 108, 16, 8, "#ffe28a"), rect(144, 116, 8, 12, "#ffe28a")]
    parts += [rect(128, 64, 8, 160, "#c9a66d"), rect(40, 136, 208, 8, "#c9a66d"), rect(32, 224, 224, 8, "#d9bb83")]
    temperature = "--" if weather["temperature"] is None else weather["temperature"]
    sign = ''.join([
        rect(96, 244, 90, 28, "#304359"), rect(102, 250, 78, 16, "#172638"),
        text(141, 261, f"HB {temperature}°F", 11, "#f5d98a",
             'text-anchor="middle" dominant-baseline="middle" letter-spacing="0.2px"'),
    ])
    parts.append(f'<g class="weather-sign">{sign}</g>')
    return "".join(parts)


def draw_nameplate() -> str:
    plate = ''.join([rect(318, 52, 228, 40, "#c9b98f"), rect(324, 58, 216, 28, "#e4d7b3"),
                     text(432, 75, "KEENAN FRANCISCO", 13, "#27334a",
                          'text-anchor="middle" dominant-baseline="middle" font-weight="700" letter-spacing="0.4px"')])
    return f'<g class="nameplate">{plate}</g>'


def draw_clock() -> str:
    return "".join([rect(568, 44, 48, 48, "#070d18"), rect(576, 52, 32, 32, "#d6c99f"),
                    rect(588, 58, 4, 16, "#35435a"), rect(588, 70, 12, 4, "#35435a")])


SCROLL_DISTANCE = 176  # screen height (152) + one line (24); matches the scroll-up keyframe


def draw_desk(commits: list[str]) -> str:
    messages = commits[:4] if commits else ["shipping quietly"]
    line_spacing = 24
    loop_distance = SCROLL_DISTANCE  # the repeat copy must start below the 152px screen
    line_nodes = [text(304, 128 + i * line_spacing, message, 10, "#82efab")
                  for i, message in enumerate(messages)]
    line_nodes += [text(304, 128 + loop_distance + i * line_spacing, message, 10, "#82efab")
                   for i, message in enumerate(messages)]
    lines = ''.join(line_nodes)
    screen = (rect(288, 96, 288, 168, "#080e18", 'class="monitor-frame"') + rect(296, 104, 272, 152, "#142426") +
              f'<defs><clipPath id="monitor-clip">{rect(296, 104, 272, 152, "#fff")}</clipPath></defs>' +
              f'<g clip-path="url(#monitor-clip)"><g class="commit-scroll">{lines}</g></g>' +
              rect(548, 232, 8, 12, "#82efab", 'class="cursor"'))
    mug = "".join([rect(604, 300, 32, 28, "#c7d2d0"), rect(636, 304, 12, 16, "#c7d2d0"), rect(612, 304, 16, 16, "#724a37")])
    return "".join([
        rect(228, 352, 432, 10, "#342b2b", 'opacity="0.42"'),
        rect(208, 328, 472, 16, "#966b48"), rect(216, 344, 456, 8, "#68472f"),
        screen, rect(272, 264, 328, 8, "#39475b"), rect(408, 272, 48, 48, "#687386"),
        rect(408, 264, 48, 8, "#8993a2"), rect(376, 320, 112, 8, "#9b704a"), mug,
        '<rect x="286" y="312" width="132" height="48" fill="url(#lamp-glow)"/>',
        '<rect x="348" y="316" width="168" height="36" fill="url(#monitor-desk-glow)"/>',
        *[detail_rect(x, 332, 42, 2, "#a77951") for x in (228, 282, 510, 564)],
    ])


def draw_chair() -> str:
    backrest = ''.join([rect(396, 322, 48, 6, "#243146"), rect(384, 328, 72, 36, "#243146"),
                        rect(390, 364, 60, 6, "#243146"), rect(396, 334, 48, 24, "#35445b")])
    base = ''.join([rect(378, 370, 84, 12, "#273447"), rect(414, 382, 12, 24, "#354257"),
                    rect(390, 406, 60, 6, "#273447")])
    return f'<g class="chair">{backrest}{base}</g>'


def draw_lamp() -> str:
    lamp = ''.join([rect(324, 322, 42, 6, "#554431"), rect(342, 316, 12, 6, "#d0a962"),
                    rect(342, 310, 6, 6, "#d0a962"), rect(336, 304, 6, 6, "#d0a962"),
                    rect(330, 298, 6, 6, "#d0a962"), rect(318, 292, 18, 6, "#d8b875"),
                    rect(312, 292, 6, 12, "#8b7048"), rect(318, 298, 12, 6, "#f5d77d")])
    return f'<g class="desk-lamp">{lamp}</g>'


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
    parts.append(draw_rocket())
    return "".join(parts)


def draw_rocket() -> str:
    return ''.join([rect(792, 42, 8, 6, "#e7e9e5"), rect(786, 48, 20, 6, "#e7e9e5"),
                    rect(780, 54, 32, 12, "#e7e9e5"), rect(786, 66, 20, 42, "#e7e9e5"),
                    rect(780, 90, 6, 24, "#e7e9e5"), rect(806, 90, 6, 24, "#e7e9e5"),
                    rect(792, 76, 8, 8, "#5bb9d2"), rect(780, 96, 6, 8, "#d95f59"),
                    rect(806, 96, 6, 8, "#d95f59")])


def draw_wall_section() -> str:
    parts = [rect(712, 184, 112, 104, "#202b40"), rect(720, 184, 8, 104, "#9b704a"),
             rect(808, 184, 8, 104, "#9b704a"), rect(752, 184, 8, 104, "#805b3c"),
             rect(792, 184, 8, 104, "#805b3c"), rect(728, 208, 96, 8, "#398bc5"),
             rect(728, 240, 96, 8, "#cc5552"), rect(744, 200, 8, 24, "#398bc5"),
             rect(800, 232, 8, 24, "#cc5552")]
    # Small stepped bezel overlaps a stud; its dark screen carries a fine scan grid.
    parts += [rect(738, 216, 36, 6, "#080d16"), rect(732, 222, 48, 48, "#080d16"),
              rect(738, 270, 36, 6, "#080d16"), rect(750, 222, 12, 4, "#52616c"),
              rect(738, 228, 36, 36, "#11212c")]
    parts += [detail_rect(738, y, 36, 2, "#3e9ba7") for y in (234, 246, 258)]
    parts += [detail_rect(x, 228, 2, 36, "#3e9ba7") for x in (744, 756, 768)]
    parts += [rect(756, 246, 6, 6, "#f4d66f")]
    return "".join(parts)


def draw_plant() -> str:
    return "".join([rect(56, 276, 40, 8, "#815539"), rect(60, 284, 32, 16, "#a56f47"),
                    rect(68, 236, 8, 40, "#56845b"), rect(48, 244, 20, 12, "#70a76b"),
                    rect(76, 232, 20, 12, "#79b16e"), rect(56, 260, 16, 12, "#6b9a5e"),
                    rect(80, 252, 16, 12, "#5e945e")])


def draw_cat() -> str:
    body = ''.join([
        rect(120, 396, 78, 24, "#d0b694"), rect(126, 384, 66, 36, "#d0b694"),
        rect(138, 378, 48, 42, "#d0b694"),
        rect(108, 390, 36, 24, "#d0b694"),
        rect(108, 378, 6, 12, "#d0b694"), rect(114, 372, 6, 18, "#d0b694"),
        rect(120, 378, 6, 12, "#d0b694"),
        rect(132, 378, 6, 12, "#d0b694"), rect(138, 372, 6, 18, "#d0b694"),
        rect(144, 378, 6, 12, "#d0b694"),
        rect(114, 380, 6, 6, "#ad8965"), rect(138, 380, 6, 6, "#ad8965"),
        detail_rect(114, 396, 6, 2, "#514957"), detail_rect(126, 396, 6, 2, "#514957"),
        rect(138, 402, 4, 4, "#d77f88"),
        detail_rect(162, 384, 10, 3, "#ad8965"), detail_rect(180, 390, 10, 3, "#ad8965"),
        rect(126, 408, 42, 6, "#937454"), rect(120, 402, 6, 12, "#937454"),
        rect(138, 414, 30, 6, "#937454"),
    ])
    shadow = rect(114, 420, 84, 6, "#342b2b", 'opacity="0.34"')
    return ('<g class="cat" transform="translate(156 0)">' + shadow +
            f'<g class="cat-breathing">{body}</g>' +
            text(108, 366, "z", 10, "#d7c9b6", 'class="sleep-z"') + '</g>')


def render_svg(weather: dict, commits: list[str], languages: list[str], updated: str | None = None) -> str:
    stamp = updated or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    parts = [draw_background(), draw_lighting(weather), draw_floor_light(weather), draw_window(weather),
             draw_nameplate(), draw_clock(), draw_shelf(languages), draw_wall_section(), draw_plant(),
             draw_desk(commits), draw_lamp(), draw_chair(), draw_cat(),
             text(684, 428, f"updated {stamp}", 9, "#aebbd0")]
    return '''<svg xmlns="http://www.w3.org/2000/svg" width="840" height="440" viewBox="0 0 840 440" shape-rendering="crispEdges" role="img" aria-label="A pixel art home office in Huntington Beach">
<style>
@keyframes rain-fall { from { transform: translateY(-12px); } to { transform: translateY(12px); } }
@keyframes scroll-up { from { transform: translateY(0); } to { transform: translateY(-176px); } }
@keyframes cursor-blink { 0%, 49% { opacity: 1; } 50%, 100% { opacity: 0; } }
@keyframes cat-breathe { 0%, 100% { transform: translateY(0) scale(1); } 50% { transform: translateY(-1px) scale(1.01); } }
@keyframes z-float { 0%, 55%, 100% { opacity: 0; transform: translateY(0); } 62% { opacity: .85; } 90% { opacity: 0; transform: translateY(-10px); } }
.rain { animation: rain-fall 1.2s linear infinite; }
.commit-scroll { animation: scroll-up 18s linear infinite; }
.cursor { animation: cursor-blink 1s steps(1) infinite; }
.cat-breathing { transform-box: fill-box; transform-origin: center; animation: cat-breathe 4s ease-in-out infinite; }
.sleep-z { animation: z-float 4s ease-out infinite; }
@media (prefers-reduced-motion: reduce) { .rain, .commit-scroll, .cursor, .cat-breathing, .sleep-z { animation: none !important; } }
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
