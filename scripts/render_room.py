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


SHADOW_FILL = "#080e18"
SHADOW_OPACITY = "0.35"


def raw_rect(x: int, y: int, w: int, h: int, fill: str, extra: str = "") -> str:
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{fill}" {extra}/>'


def shadowed_object(name: str, x: int, y: int, w: int, h: int, content: str) -> str:
    shadow = raw_rect(x + 4, y + 4, w, h, SHADOW_FILL,
                      f'class="shadow" opacity="{SHADOW_OPACITY}"')
    return (f'<g class="{name}" data-object-x="{x}" data-object-y="{y}" '
            f'data-object-width="{w}" data-object-height="{h}">{shadow}{content}</g>')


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
        '<radialGradient id="monitor-desk-glow"><stop stop-color="#66e49a" stop-opacity=".12"/>'
        '<stop offset="1" stop-color="#66e49a" stop-opacity="0"/></radialGradient>',
        '</defs>',
    ])
    return ''.join([
        gradients,
        '<rect x="252" y="64" width="360" height="280" fill="url(#monitor-glow)"/>',
    ])


def draw_floor_light(weather: dict) -> str:
    kind, is_day = weather["kind"], weather["is_day"]
    color = "#ffe8b0" if is_day else "#cfe3ff"
    daytime_opacity = {"clear": 0.18, "cloudy": 0.14, "fog": 0.11, "rain": 0.13, "storm": 0.10}
    nighttime_opacity = {"clear": 0.13, "cloudy": 0.12, "fog": 0.10, "rain": 0.11, "storm": 0.09}
    opacity = (daytime_opacity if is_day else nighttime_opacity)[kind]
    steps = ''.join(rect(x, y, 84, 18, color)
                    for x, y in ((78, 354), (96, 372), (114, 390), (132, 408)))
    return f'<g class="floor-light" opacity="{opacity:.3f}">{steps}</g>'


def draw_window(weather: dict) -> str:
    is_day, kind = weather["is_day"], weather["kind"]
    sky = {"clear": "#69b6d2", "cloudy": "#718da8", "fog": "#9aa9b3", "rain": "#536d89", "storm": "#35445f"}[kind]
    if not is_day:
        sky = {"clear": "#182d54", "cloudy": "#263950", "fog": "#495765", "rain": "#1f304a", "storm": "#171f36"}[kind]
    frame = [raw_rect(30, 54, 222, 174, "#c9a66d", 'class="window-frame"'),
             raw_rect(42, 66, 198, 150, sky, 'class="window-glass"'),
             raw_rect(42, 138, 198, 78, "#236b83"),
             raw_rect(42, 174, 198, 42, "#164e70"),
             raw_rect(42, 138, 198, 4, "#d5ded5")]
    if kind == "clear":
        frame += [rect(184, 84, 24, 24, "#ffd36d" if is_day else "#e3e8da")]
        if not is_day:
            frame += [rect(88, 84, 4, 4, "#e5e9df"), rect(136, 100, 4, 4, "#e5e9df"), rect(224, 76, 4, 4, "#e5e9df")]
    if kind == "cloudy":
        frame += [rect(72, 92, 48, 16, "#d1d8d9"), rect(88, 84, 32, 24, "#d1d8d9"), rect(160, 108, 56, 16, "#c3cdd1")]
    if kind == "fog":
        frame += [rect(48, 88, 192, 8, "#c3d0d1"), rect(48, 112, 192, 8, "#d0d8d5"), rect(48, 126, 192, 8, "#a8c0c1")]
    if kind in ("rain", "storm"):
        rain = ''.join(rect(x, 78 + (i % 3) * 16, 4, 14, "#a7ccdc") for i, x in enumerate(range(64, 232, 16)))
        frame += [f'<g class="rain">{rain}</g>']
        if kind == "storm":
            frame += [rect(144, 92, 8, 20, "#ffe28a"), rect(136, 108, 16, 8, "#ffe28a"), rect(144, 116, 8, 12, "#ffe28a")]
    frame += [raw_rect(135, 66, 12, 150, "#c9a66d", 'class="window-vertical-mullion"'),
              raw_rect(42, 126, 198, 12, "#c9a66d", 'class="window-horizontal-mullion"')]
    temperature = "--" if weather["temperature"] is None else weather["temperature"]
    sign = ''.join([
        raw_rect(96, 246, 90, 30, "#304359", 'class="weather-sign-frame"'),
        raw_rect(104, 254, 74, 14, "#172638"),
        text(141, 261, f"HB {temperature}°F", 11, "#f5d98a",
             'text-anchor="middle" dominant-baseline="middle" letter-spacing="0.2px"'),
    ])
    return (shadowed_object("window", 30, 54, 222, 174, ''.join(frame)) +
            shadowed_object("weather-sign", 96, 246, 90, 30, sign))


def draw_nameplate() -> str:
    plate = ''.join([raw_rect(318, 54, 228, 42, "#c9b98f", 'class="nameplate-frame"'),
                     raw_rect(326, 62, 212, 26, "#e4d7b3"),
                     text(432, 75, "KEENAN FRANCISCO", 13, "#27334a",
                          'text-anchor="middle" dominant-baseline="middle" font-weight="700" letter-spacing="0.4px"')])
    return shadowed_object("nameplate", 318, 54, 228, 42, plate)


def draw_clock() -> str:
    clock = ''.join([raw_rect(568, 44, 48, 48, "#070d18", 'class="clock-frame"'),
                     raw_rect(576, 52, 32, 32, "#d6c99f"),
                     rect(588, 58, 4, 16, "#35435a"), rect(588, 70, 12, 4, "#35435a")])
    return shadowed_object("clock", 568, 44, 48, 48, clock)


SCROLL_DISTANCE = 176  # screen height (144) + a 32px gap; matches the scroll-up keyframe


def draw_desk(commits: list[str]) -> str:
    messages = commits[:4] if commits else ["shipping quietly"]
    line_spacing = 24
    loop_distance = SCROLL_DISTANCE  # the repeat copy must start below the 144px screen
    line_nodes = [text(304, 128 + i * line_spacing, message, 10, "#82efab")
                  for i, message in enumerate(messages)]
    line_nodes += [text(304, 128 + loop_distance + i * line_spacing, message, 10, "#82efab")
                   for i, message in enumerate(messages)]
    lines = ''.join(line_nodes)
    screen = (raw_rect(288, 96, 288, 168, "#080e18", 'class="monitor-frame"') +
              raw_rect(300, 108, 264, 144, "#142426") +
              f'<defs><clipPath id="monitor-clip">{raw_rect(300, 108, 264, 144, "#fff")}</clipPath></defs>' +
              f'<g clip-path="url(#monitor-clip)"><g class="commit-scroll">{lines}</g></g>' +
              rect(548, 232, 8, 12, "#82efab", 'class="cursor"'))
    table = ''.join([rect(208, 328, 472, 16, "#966b48"), rect(216, 344, 456, 8, "#68472f"),
                     *[detail_rect(x, 332, 42, 2, "#a77951") for x in (228, 282, 510, 564)]])
    stand = ''.join([
        raw_rect(424, 264, 16, 58, "#4b586b"),
        raw_rect(426, 264, 2, 58, "#9099a6"),
        raw_rect(396, 322, 72, 8, "#39475b"),
    ])
    mug_art = ''.join([rect(604, 300, 32, 28, "#c7d2d0"), rect(636, 304, 12, 16, "#c7d2d0"),
                       rect(612, 304, 16, 16, "#724a37")])
    return ''.join([
        shadowed_object("desk", 210, 330, 474, 18, table),
        draw_lamp_beam(),
        shadowed_object("monitor", 288, 96, 288, 168,
                        screen + f'<g class="monitor-stand">{stand}</g>'),
        draw_keyboard(),
        draw_mouse(),
        shadowed_object("mug", 606, 300, 42, 30, mug_art),
        '<rect x="348" y="316" width="168" height="36" fill="url(#monitor-desk-glow)"/>',
    ])


def draw_chair() -> str:
    # Office chair seen from behind, centered at x=420 in front of the desk: rounded backrest
    # with seams, armrests, seat edge, gas-lift post, and a star base on wheels.
    back, cushion, seam, edge = "#26344a", "#33435c", "#2a3850", "#46587a"
    backrest = ''.join([
        rect(390, 318, 60, 6, back),            # rounded top (first two rects: see chair test)
        rect(378, 324, 84, 40, back),
        rect(384, 364, 72, 4, back),            # rounded bottom
        rect(386, 328, 68, 30, cushion),
        raw_rect(386, 342, 68, 2, seam), raw_rect(419, 328, 2, 30, seam),
        raw_rect(380, 326, 2, 36, edge),        # left edge highlight
    ])
    arms = ''.join([
        rect(364, 348, 12, 4, "#1d2738"), rect(368, 352, 4, 16, "#1d2738"),
        rect(464, 348, 12, 4, "#1d2738"), rect(468, 352, 4, 16, "#1d2738"),
    ])
    seat = ''.join([rect(370, 368, 100, 8, "#1f2a3c"), raw_rect(370, 368, 100, 2, "#3a4a63")])
    post = ''.join([rect(416, 376, 8, 20, "#4b586b"), raw_rect(416, 376, 2, 20, "#8a95a5")])
    base = ''.join([
        rect(386, 396, 68, 4, "#273447"),
        rect(376, 398, 12, 4, "#273447"), rect(452, 398, 12, 4, "#273447"),
        rect(374, 402, 6, 6, "#121925"), rect(460, 402, 6, 6, "#121925"),
        rect(417, 400, 6, 6, "#121925"),
    ])
    return f'<g class="chair">{backrest}{arms}{seat}{post}{base}</g>'


def draw_lamp_beam() -> str:
    # Lamp light: a soft round halo around the bulb (smooth gradient, fades to nothing) and a
    # warm lit patch on the desk top below it. A stepped cone over the dark wall read as grey smoke.
    halo = ('<defs><radialGradient id="bulb-glow"><stop offset="0" stop-color="#ffe7a8" stop-opacity="0.45"/>'
            '<stop offset="1" stop-color="#ffe7a8" stop-opacity="0"/></radialGradient></defs>'
            '<circle cx="231" cy="280" r="34" fill="url(#bulb-glow)"/>')
    pool = ''.join([
        raw_rect(204, 330, 56, 2, "#d9a96d"),
        raw_rect(212, 332, 40, 2, "#c99a62"),
    ])
    return f'<g class="lamp-beam">{halo}{pool}</g>'


def draw_keyboard() -> str:
    keys = []
    for row, y in enumerate((336, 340, 344)):
        offset = 2 if row == 1 else 0
        keys.extend(raw_rect(x + offset, y, 4, 2, "#8794a8")
                    for x in range(356, 484, 8))
    keys.append(raw_rect(388, 344, 28, 2, "#b0bbc8"))
    body = ''.join([raw_rect(350, 334, 140, 14, "#222f43"),
                    raw_rect(354, 336, 132, 8, "#35445a"), *keys])
    return f'<g class="keyboard">{body}</g>'


def draw_mouse() -> str:
    mouse = ''.join([
        raw_rect(504, 334, 20, 14, "#263449"),
        raw_rect(508, 336, 12, 6, "#56657b"),
        raw_rect(513, 336, 2, 4, "#aeb9c7"),
    ])
    return f'<g class="mouse">{mouse}</g>'


def draw_lamp() -> str:
    # Classic desk lamp: base on the desk, lower arm up-right to a joint, upper arm back
    # up-left to a cone shade that hangs over the desk and points down.
    base = ''.join([
        raw_rect(214, 324, 40, 6, "#514332"),
        raw_rect(220, 318, 28, 6, "#79603d"),
        raw_rect(224, 318, 16, 2, "#b18b54"),
    ])
    arms = ''.join([raw_rect(x, y, 6, 6, "#c99f5b") for x, y in (
        (234, 312), (240, 306), (246, 300), (250, 294), (254, 288), (258, 282),  # lower arm
        (250, 266), (244, 262), (238, 258),                                      # upper arm
    )])
    joint = ''.join([
        raw_rect(256, 272, 12, 12, "#4e4638"),
        raw_rect(260, 276, 4, 4, "#e2c47b"),
    ])
    shade = ''.join([
        raw_rect(222, 258, 18, 6, "#a9824e"),
        raw_rect(216, 264, 30, 6, "#c39d5b"),
        raw_rect(210, 270, 42, 6, "#d6b472"),
        raw_rect(224, 276, 14, 4, "#fff0ac"),
        raw_rect(228, 276, 6, 4, "#fff8d1"),
    ])
    lamp = f'{base}{arms}{joint}{shade}'
    return f'<g class="lamp"><g class="desk-lamp">{lamp}</g></g>'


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
    return shadowed_object("shelf", 624, 114, 192, 18, "".join(parts))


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
    return shadowed_object("wall-section", 714, 186, 114, 102, "".join(parts))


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
    cat_art = ('<g transform="translate(156 0)">' + f'<g class="cat-breathing">{body}</g>' +
               text(108, 366, "z", 10, "#d7c9b6", 'class="sleep-z"') + '</g>')
    # A round cat gets a soft contact shadow under its body (same +4,+4 direction), not a box.
    contact = ''.join(raw_rect(x, y, w, 4, SHADOW_FILL, f'class="contact-shadow" opacity="{SHADOW_OPACITY}"')
                      for x, y, w in ((280, 420, 76), (288, 424, 60)))
    return (f'<g class="cat" data-shadow="contact" data-object-x="264" data-object-y="372" '
            f'data-object-width="90" data-object-height="48">{contact}{cat_art}</g>')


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
