import json
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import MagicMock, patch

import scripts.render_room as render_room


ROOT = Path(__file__).resolve().parents[1]
FIXTURE_PATH = ROOT / "tests" / "fixture.json"


class RenderRoomTests(unittest.TestCase):
    def setUp(self):
        self.fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))

    def test_fixture_render_is_well_formed_svg(self):
        weather, commits, languages = render_room.get_inputs(self.fixture)
        root = ET.fromstring(render_room.render_svg(weather, commits, languages, "2026-11-28 00:00 UTC"))
        self.assertEqual(root.attrib["viewBox"], "0 0 840 440")
        self.assertIn("HB 64°F", "".join(root.itertext()))

    def test_commits_exclude_job_board_and_forks_and_merge_newest_first(self):
        weather, commits, _ = render_room.get_inputs(self.fixture)
        self.assertEqual(commits[0], render_room.shorten_message("project-two > Ship newest improvement"))
        self.assertTrue(commits[1].startswith("project-one > "))
        self.assertTrue(commits[1].endswith("…"))
        self.assertTrue(commits[2].startswith("project-three > "))
        self.assertTrue(commits[2].endswith("…"))
        self.assertTrue(all(len(message) <= render_room.SCREEN_CHARS for message in commits))
        self.assertNotIn("job-board", " ".join(commits))
        self.assertNotIn("borrowed-fork", " ".join(commits))

    def test_profile_repo_own_commits_are_excluded(self):
        repos = [{"name": "keenanfrancisco", "fork": False, "private": False},
                 {"name": "real-project", "fork": False, "private": False}]
        commit = lambda msg: [{"commit": {"message": msg, "committer": {"date": "2026-11-29T12:00:00Z"}}}]
        commits = render_room.gather_commits(repos, {"keenanfrancisco": commit("Update room"),
                                                     "real-project": commit("Real work")})
        self.assertEqual(commits, ["real-project > Real work"])
        self.assertNotIn("private-project", " ".join(commits))

    def test_missing_and_failed_repo_commit_fetches_are_skipped(self):
        repos = [
            {"name": "missing", "fork": False, "private": False},
            {"name": "failed", "fork": False, "private": False},
            {"name": "valid", "fork": False, "private": False},
        ]
        mapped = {"valid": [{"commit": {"committer": {"date": "2026-11-28T18:00:00Z"},
                                            "message": "Keep this commit"}}]}
        self.assertEqual(render_room.gather_commits(repos, mapped), ["valid > Keep this commit"])

        def fetch(url, headers=None):
            if "/valid/commits?" in url:
                return mapped["valid"]
            raise RuntimeError("repo unavailable")

        with patch.object(render_room, "fetch_json", side_effect=fetch):
            self.assertEqual(render_room.gather_commits(repos), ["valid > Keep this commit"])

    def test_nws_temperature_description_and_daylight_are_parsed(self):
        weather = render_room.gather_weather({"nws": {"properties": {
            "temperature": {"value": 20}, "textDescription": "Mostly Cloudy",
            "icon": "https://api.weather.gov/icons/land/day/cloudy",
        }}})
        self.assertEqual(weather, {"temperature": 68, "kind": "cloudy", "is_day": True})

    def test_nws_request_uses_required_user_agent_and_timeout(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps(
            self.fixture["weather"]["nws"]
        ).encode("utf-8")
        with patch.object(render_room.urllib.request, "urlopen", return_value=response) as urlopen:
            render_room.gather_weather()
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, render_room.NWS_URL)
        self.assertEqual(request.get_header("User-agent"), "keenanfrancisco-profile-room")
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 10)

    def test_nws_description_keywords_map_to_weather_styles(self):
        cases = {
            "Thunderstorms": "storm", "Light drizzle": "rain", "Hazy mist": "fog",
            "Overcast": "cloudy", "Sunny": "clear",
        }
        for description, expected in cases.items():
            with self.subTest(description=description):
                weather = render_room.gather_weather({"nws": {"properties": {
                    "temperature": {"value": 10}, "textDescription": description, "icon": "/night/clear",
                }}})
                self.assertEqual(weather["kind"], expected)
                self.assertFalse(weather["is_day"])

    def test_open_meteo_weather_codes_map_to_all_styles(self):
        cases = {0: "clear", 3: "cloudy", 45: "fog", 61: "rain", 95: "storm"}
        for code, expected in cases.items():
            with self.subTest(code=code):
                weather = render_room.open_meteo_weather({
                    "temperature_2m": 64.4, "weather_code": code, "is_day": 1,
                })
                self.assertEqual(weather["kind"], expected)

    def test_null_nws_temperature_falls_back_to_open_meteo(self):
        weather = render_room.gather_weather({
            "nws": {"properties": {"temperature": {"value": None}, "textDescription": "Rain", "icon": "/night/rain"}},
            "open_meteo": self.fixture["weather"]["open_meteo"],
        })
        self.assertEqual(weather, {"temperature": 64, "kind": "cloudy", "is_day": True})

    def test_failed_nws_request_falls_back_to_open_meteo(self):
        def fetch(url, headers=None):
            if url == render_room.NWS_URL:
                raise RuntimeError("NWS unavailable")
            return {"current": {"temperature_2m": 52.6, "weather_code": 61, "is_day": 1}}

        with patch.object(render_room, "fetch_json", side_effect=fetch):
            weather = render_room.gather_weather()
        self.assertEqual(weather, {"temperature": 53, "kind": "rain", "is_day": True})

    def test_both_weather_sources_failing_shows_unknown_temperature(self):
        with patch.object(render_room, "fetch_json", side_effect=RuntimeError("offline")):
            weather, commits, languages = render_room.get_inputs()
        svg = render_room.render_svg(weather, commits, languages, "2026-11-28 00:00 UTC")
        self.assertIsNone(weather["temperature"])
        self.assertIn("HB --°F", svg)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "fallback.svg"
            output.write_text(svg, encoding="utf-8")
            self.assertEqual(ET.parse(output).getroot().tag, "{http://www.w3.org/2000/svg}svg")
            self.assertIn("shipping quietly", output.read_text(encoding="utf-8"))

    def test_untrusted_commit_text_is_escaped(self):
        svg = render_room.render_svg(render_room.gather_weather(self.fixture["weather"]),
                                     ['<script>&"\''], [], "2026-11-28 00:00 UTC")
        self.assertIn("&lt;script&gt;&amp;&quot;&#x27;", svg)
        ET.fromstring(svg)

    def test_languages_are_deduped_ranked_and_capped(self):
        languages = render_room.gather_languages(self.fixture["repos"])
        self.assertEqual(languages, ["Python", "TypeScript", "Swift", "HTML", "Shell", "CSS"])
        self.assertNotIn("Go", render_room.gather_languages([self.fixture["repos"][-1]]))

    def test_long_commit_message_is_truncated_to_screen_width(self):
        shortened = render_room.shorten_message("A" * 60)
        self.assertEqual(len(shortened), render_room.SCREEN_CHARS)
        self.assertTrue(shortened.endswith("…"))

    def test_single_commit_is_spaced_for_a_clean_scroll_loop(self):
        svg = render_room.render_svg({"temperature": 64, "kind": "clear", "is_day": True},
                                    ["One commit"], [], "2026-11-28 00:00 UTC")
        root = ET.fromstring(svg)
        ns = {"s": "http://www.w3.org/2000/svg"}
        scroll = root.find('.//s:g[@class="commit-scroll"]', ns)
        texts = scroll.findall("s:text", ns)
        self.assertEqual([node.text for node in texts], ["One commit", "One commit"])
        self.assertGreaterEqual(abs(int(texts[1].attrib["y"]) - int(texts[0].attrib["y"])), 80)

    def test_shelf_pads_to_five_spines(self):
        fragment = render_room.draw_shelf(["Python"])
        root = ET.fromstring(f'<svg xmlns="http://www.w3.org/2000/svg">{fragment}</svg>')
        fills = [node.attrib["fill"] for node in root.findall(".//{http://www.w3.org/2000/svg}rect")]
        book_fills = {"#4b9cdb", "#667080", "#806957", "#6e746c", "#756854"}
        self.assertEqual(sum(fill in book_fills for fill in fills), 5)


if __name__ == "__main__":
    unittest.main()


class MonitorClipTests(unittest.TestCase):
    def test_scrolling_group_sits_inside_a_static_clipped_group(self):
        # The clip must not move with the scroll transform, or text escapes the screen (seen live 2026-12-01).
        svg = render_room.render_svg({"temperature": 60, "kind": "clear", "is_day": True},
                                     ["a > one", "b > two", "c > three"], [], "2026-12-01 00:00 UTC")
        root = ET.fromstring(svg)
        ns = "{http://www.w3.org/2000/svg}"
        scrolling = [g for g in root.iter(ns + "g") if "commit-scroll" in g.get("class", "")]
        self.assertEqual(len(scrolling), 1)
        self.assertIsNone(scrolling[0].get("clip-path"))
        clipped = [g for g in root.iter(ns + "g") if g.get("clip-path") == "url(#monitor-clip)"]
        self.assertEqual(len(clipped), 1)
        self.assertIn(scrolling[0], list(clipped[0]))

    def test_monitor_is_near_sixteen_by_nine_and_fits_four_lines(self):
        svg = render_room.render_svg({"temperature": 60, "kind": "clear", "is_day": True},
                                     ["one", "two", "three", "four"], [], "2026-12-02 00:00 UTC")
        root = ET.fromstring(svg)
        ns = "{http://www.w3.org/2000/svg}"
        clip_rect = root.find(f".//{ns}clipPath[@id='monitor-clip']/{ns}rect")
        ratio = int(clip_rect.get("width")) / int(clip_rect.get("height"))
        self.assertAlmostEqual(ratio, 16 / 9, delta=0.06)
        scroll = root.find(f".//{ns}g[@class='commit-scroll']")
        lines = scroll.findall(f"{ns}text")[:4]
        self.assertEqual([line.text for line in lines], ["one", "two", "three", "four"])
        self.assertTrue(all(int(line.get("y")) < int(clip_rect.get("y")) + int(clip_rect.get("height"))
                            for line in lines))


class RoomPolishTests(unittest.TestCase):
    def _render(self, is_day, kind="clear"):
        return ET.fromstring(render_room.render_svg(
            {"temperature": 64, "kind": kind, "is_day": is_day}, [], [], "2026-12-02 00:00 UTC"
        ))

    def test_polish_objects_and_cat_animations_are_present(self):
        root = self._render(True)
        classes = {name for node in root.iter() for name in node.get("class", "").split()}
        self.assertTrue({"desk-lamp", "chair", "floor-light", "cat-breathing", "sleep-z"} <= classes)

    def test_monitor_rectangles_do_not_exceed_frame_width(self):
        ns = "{http://www.w3.org/2000/svg}"
        monitor = self._render(True).find(f".//{ns}g[@class='monitor']")
        frame = monitor.find(f".//{ns}rect[@class='monitor-frame']")
        frame_width = float(frame.get("width"))
        self.assertTrue(all(float(rect.get("width")) <= frame_width
                            for rect in monitor.iter(ns + "rect")))

    def test_keyboard_group_is_present(self):
        ns = "{http://www.w3.org/2000/svg}"
        self.assertIsNotNone(self._render(True).find(f".//{ns}g[@class='keyboard']"))

    def test_lamp_group_is_present(self):
        ns = "{http://www.w3.org/2000/svg}"
        self.assertIsNotNone(self._render(True).find(f".//{ns}g[@class='lamp']"))

    def test_floor_light_color_changes_between_night_and_day(self):
        ns = "{http://www.w3.org/2000/svg}"
        day = self._render(True).find(f".//{ns}g[@class='floor-light']/{ns}rect").get("fill")
        night = self._render(False).find(f".//{ns}g[@class='floor-light']/{ns}rect").get("fill")
        self.assertNotEqual(day, night)

    def test_floor_light_is_one_unstriped_shape_clear_of_the_cat(self):
        ns = "{http://www.w3.org/2000/svg}"
        root = self._render(True)
        light = root.find(f".//{ns}g[@class='floor-light']")
        steps = light.findall(f"{ns}rect")
        self.assertEqual(len(steps), 4)
        self.assertEqual(len({step.get("fill") for step in steps}), 1)
        self.assertGreaterEqual(float(light.get("opacity")), 0.12)
        self.assertLessEqual(float(light.get("opacity")), 0.18)
        cloudy = self._render(True, "cloudy").find(f".//{ns}g[@class='floor-light']")
        self.assertGreaterEqual(float(cloudy.get("opacity")), 0.12)
        self.assertLess(float(cloudy.get("opacity")), float(light.get("opacity")))
        cat = root.find(f".//{ns}g[@class='cat']")
        light_right = max(int(step.get("x")) + int(step.get("width")) for step in steps)
        cat_left = int(cat.get("data-object-x"))
        self.assertGreater(cat_left, light_right)

    def test_chair_is_centered_foreground_backrest(self):
        ns = "{http://www.w3.org/2000/svg}"
        chair = self._render(True).find(f".//{ns}g[@class='chair']")
        back = chair.findall(f"{ns}rect")[:3]
        self.assertEqual(int(back[1].get("width")), 84)
        self.assertEqual(int(back[0].get("x")) + int(back[0].get("width")) // 2, 420)
        self.assertLess(int(back[0].get("y")), 328)

    def test_new_animations_are_disabled_for_reduced_motion(self):
        root = self._render(True)
        style = root.find("{http://www.w3.org/2000/svg}style").text
        media_rule = re.search(r"@media \(prefers-reduced-motion: reduce\)\s*\{([^}]*)\}", style)
        self.assertIsNotNone(media_rule)
        reduced_classes = set(re.findall(r"\.([\w-]+)", media_rule.group(1)))
        self.assertTrue({"cat-breathing", "sleep-z"} <= reduced_classes)

    def test_nameplate_and_weather_sign_text_and_boxes_are_centered(self):
        ns = "{http://www.w3.org/2000/svg}"
        root = self._render(True)
        plate = root.find(f".//{ns}g[@class='nameplate']")
        plate_box = plate.find(f"{ns}rect[@class='nameplate-frame']")
        plate_text = plate.find(f"{ns}text")
        monitor = root.find(f".//{ns}rect[@class='monitor-frame']")
        self.assertEqual(plate_text.get("text-anchor"), "middle")
        self.assertEqual(plate_text.get("dominant-baseline"), "middle")
        plate_center_x = float(plate_box.get("x")) + float(plate_box.get("width")) / 2
        plate_center_y = float(plate_box.get("y")) + float(plate_box.get("height")) / 2
        monitor_center_x = float(monitor.get("x")) + float(monitor.get("width")) / 2
        self.assertLessEqual(abs(float(plate_text.get("x")) - plate_center_x), 1)
        self.assertLessEqual(abs(float(plate_text.get("y")) - plate_center_y), 1)
        self.assertLessEqual(abs(plate_center_x - monitor_center_x), 2)

        sign = root.find(f".//{ns}g[@class='weather-sign']")
        sign_box = sign.find(f"{ns}rect[@class='weather-sign-frame']")
        sign_text = sign.find(f"{ns}text")
        window = root.find(f".//{ns}rect[@class='window-frame']")
        self.assertEqual(sign_text.get("text-anchor"), "middle")
        sign_center_x = float(sign_box.get("x")) + float(sign_box.get("width")) / 2
        sign_center_y = float(sign_box.get("y")) + float(sign_box.get("height")) / 2
        window_center_x = float(window.get("x")) + float(window.get("width")) / 2
        self.assertLessEqual(abs(float(sign_text.get("x")) - sign_center_x), 1)
        self.assertLessEqual(abs(float(sign_text.get("y")) - sign_center_y), 1)
        self.assertLessEqual(abs(sign_center_x - window_center_x), 2)

    def test_all_object_shadows_share_the_same_offset_fill_and_opacity(self):
        ns = "{http://www.w3.org/2000/svg}"
        root = self._render(True)
        groups = [group for group in root.iter(ns + "g") if "data-object-x" in group.attrib
                  and group.get("data-shadow") != "contact"]
        names = {group.get("class") for group in groups}
        self.assertEqual(names, {"window", "nameplate", "clock", "monitor", "weather-sign",
                                 "shelf", "wall-section", "desk", "mug"})
        shadows = []
        for group in groups:
            shadow = group.find(f"{ns}rect[@class='shadow']")
            self.assertIsNotNone(shadow)
            self.assertEqual(float(shadow.get("x")), float(group.get("data-object-x")) + 4)
            self.assertEqual(float(shadow.get("y")), float(group.get("data-object-y")) + 4)
            self.assertEqual(float(shadow.get("width")), float(group.get("data-object-width")))
            self.assertEqual(float(shadow.get("height")), float(group.get("data-object-height")))
            shadows.append(shadow)
        self.assertEqual({shadow.get("fill") for shadow in shadows}, {render_room.SHADOW_FILL})
        self.assertEqual({shadow.get("opacity") for shadow in shadows}, {render_room.SHADOW_OPACITY})

    def test_window_and_framed_objects_have_even_borders(self):
        ns = "{http://www.w3.org/2000/svg}"
        root = self._render(True)

        def borders(outer, inner):
            return (
                int(inner.get("x")) - int(outer.get("x")),
                int(outer.get("x")) + int(outer.get("width")) - int(inner.get("x")) - int(inner.get("width")),
                int(inner.get("y")) - int(outer.get("y")),
                int(outer.get("y")) + int(outer.get("height")) - int(inner.get("y")) - int(inner.get("height")),
            )

        window = root.find(f".//{ns}rect[@class='window-frame']")
        glass = root.find(f".//{ns}rect[@class='window-glass']")
        self.assertEqual(borders(window, glass), (12, 12, 12, 12))
        vertical = root.find(f".//{ns}rect[@class='window-vertical-mullion']")
        horizontal = root.find(f".//{ns}rect[@class='window-horizontal-mullion']")
        self.assertEqual((int(vertical.get("width")), int(horizontal.get("height"))), (12, 12))
        plate_inner = next(rect for rect in root.find(f".//{ns}g[@class='nameplate']").findall(f"{ns}rect")
                           if rect.get("class") is None)
        sign_inner = next(rect for rect in root.find(f".//{ns}g[@class='weather-sign']").findall(f"{ns}rect")
                          if rect.get("class") is None)
        self.assertEqual(borders(root.find(f".//{ns}rect[@class='nameplate-frame']"), plate_inner),
                         (8, 8, 8, 8))
        self.assertEqual(borders(root.find(f".//{ns}rect[@class='weather-sign-frame']"), sign_inner),
                         (8, 8, 8, 8))
        monitor = root.find(f".//{ns}rect[@class='monitor-frame']")
        clip = root.find(f".//{ns}clipPath[@id='monitor-clip']/{ns}rect")
        self.assertEqual(borders(monitor, clip), (12, 12, 12, 12))
        clock = root.find(f".//{ns}rect[@class='clock-frame']")
        clock_face = next(rect for rect in root.find(f".//{ns}g[@class='clock']").findall(f"{ns}rect")
                          if rect.get("fill") == "#d6c99f")
        self.assertEqual(borders(clock, clock_face), (8, 8, 8, 8))

    def test_night_floor_light_fill_is_lighter_than_the_floor(self):
        ns = "{http://www.w3.org/2000/svg}"
        light = self._render(False).find(f".//{ns}g[@class='floor-light']/{ns}rect")

        def luminance(color):
            channels = [int(color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
            linear = [channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
                      for channel in channels]
            return sum(weight * channel for weight, channel in zip((0.2126, 0.7152, 0.0722), linear))

        self.assertEqual(light.get("fill"), "#cfe3ff")
        self.assertGreater(luminance(light.get("fill")), luminance("#76503a"))


class MonitorLoopTests(unittest.TestCase):
    def test_repeat_copy_starts_below_the_screen_and_keyframes_use_a_literal(self):
        # With 3 commits the loop copy was 72px below the first set on a 152px screen, so both showed (2026-12-02).
        svg = render_room.render_svg({"temperature": 60, "kind": "clear", "is_day": False},
                                     ["a > one", "b > two", "c > three"], [], "2026-12-02 00:00 UTC")
        root = ET.fromstring(svg)
        ns = "{http://www.w3.org/2000/svg}"
        group = next(g for g in root.iter(ns + "g") if "commit-scroll" in g.get("class", ""))
        ys = [float(t.get("y")) for t in group.iter(ns + "text")]
        clip = next(r for r in root.iter(ns + "rect") if r in list(next(root.iter(ns + "clipPath"))))
        self.assertGreaterEqual(ys[3] - ys[0], float(clip.get("height")))
        self.assertNotIn("var(--scroll-distance)", svg)
        self.assertIn(f"translateY(-{int(ys[3] - ys[0])}px)", svg)


class CatShadowTests(unittest.TestCase):
    def test_cat_gets_a_soft_contact_shadow_not_a_bounding_box(self):
        # A box shadow behind the round cat read as a dark rectangle (2026-12-02).
        svg = render_room.render_svg({"temperature": 60, "kind": "clear", "is_day": False},
                                     ["a > one"], [], "2026-12-02 00:00 UTC")
        root = ET.fromstring(svg)
        ns = "{http://www.w3.org/2000/svg}"
        cat = next(g for g in root.iter(ns + "g") if g.get("class") == "cat")
        self.assertIsNone(cat.find(f"{ns}rect[@class='shadow']"))
        parts = cat.findall(f"{ns}rect[@class='contact-shadow']")
        self.assertGreaterEqual(len(parts), 2)
        self.assertTrue(all(float(r.get("height")) <= 4 for r in parts))
        self.assertEqual({r.get("fill") for r in parts}, {render_room.SHADOW_FILL})
