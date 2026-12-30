import copy
import itertools
import string
import struct
import wave
import zlib
from types import SimpleNamespace

import numpy as np
import pytest
from fontbuild import build_font

from bsa import closing, kit, settings
from bsa.audio.mix import mix
from bsa.layout import H, W
from bsa.short import Line, Short, Shot, validate
from bsa.timeline import build_timeline
from tests.kitfix import KIT

K = kit.kit_from(KIT)
CARD = {"image": "C:/me/card.png", "seconds": 2.5, "voice_line": "Play with it at example dot com."}


def _short(**kw):
    return Short(slug="t", title="T", length_s=4, shots=[Shot("a", "A", "p", "s", min_s=1.0)],
                 lines=[Line("l1", "Hello there.", "a")], **kw)  # fmt: skip


def test_nothing_set_means_no_card_and_the_end_card_as_before():
    s = copy.deepcopy(settings.DEFAULTS)
    assert closing.resolve(s) is None
    s["handle"] = "me"  # a handle alone keeps the overlay end card
    assert closing.resolve(s) is None and settings.has_end_card(s)


def test_image_and_voice_line_from_settings():
    s = {"handle": "me", "website": "example.com", "closing": CARD}
    card = closing.resolve(s)
    assert card == {"image": "C:/me/card.png", "website": "example.com", "handle": "me", "seconds": 2.5,
                    "voice_line": "Play with it at example dot com."}  # fmt: skip
    assert not settings.has_end_card(s)  # the card says it once: no overlay end card
    assert settings.end_card(s) == {"handle": None, "text": None, "second": None}


def test_website_alone_makes_a_brand_card():
    card = closing.resolve({"website": "example.com", "handle": "@me"})
    assert card["image"] is None and closing.card_rows(card) == [
        ("More at", "lead"), ("example.com", "pill"), ("@me", "handle")]  # fmt: skip


def test_seconds_are_clamped():
    assert closing.clamp_seconds(0.2) == closing.MIN_S and closing.clamp_seconds(60) == closing.MAX_S
    assert closing.clamp_seconds("x") == closing.SECONDS
    assert closing.resolve({"website": "a.com", "closing": {"seconds": None}})["seconds"] == closing.SECONDS


def test_a_short_switches_it_off_or_overrides_it():
    s = {"website": "example.com", "closing": CARD}
    assert closing.resolve(s, _short(closing=False)) is None
    own = closing.resolve(s, _short(closing={"image": None, "voice_line": "Bye.", "seconds": 3}))
    assert own["image"] is None and own["voice_line"] == "Bye." and own["seconds"] == 3


def test_short_closing_is_validated():
    assert validate(_short(closing=False)) == [] and validate(_short(closing={"seconds": 2})) == []
    assert any("closing" in e for e in validate(_short(closing="yes")))
    assert any("unknown keys" in e for e in validate(_short(closing={"colour": "red"})))
    assert any("between" in e for e in validate(_short(closing={"seconds": 11})))
    bad = _short()
    bad.lines.append(Line(closing.LINE_ID, "x", "a"))
    assert any("kept for the closing line" in e for e in validate(bad))


def test_the_closing_line_is_narrated_with_the_story():
    short = _short()
    voiced = closing.with_voice_line(short, closing.resolve({"website": "a.com", "closing": CARD}))
    assert [ln.id for ln in voiced.lines] == ["l1", closing.LINE_ID] and len(short.lines) == 1
    assert closing.with_voice_line(short, closing.resolve({"website": "a.com"})) is short


def test_plan_holds_long_enough_for_the_line():
    cfg = closing.resolve({"website": "a.com", "closing": CARD})
    assert closing.plan(cfg, 101, 30, None) == {"f0": 101, "f1": 175, "n_frames": 75, "line_f0": None}
    long = closing.plan(cfg, 101, 30, 3.0)  # 0.2 + 3.0 + 0.5 s
    assert long["n_frames"] == 111 and long["line_f0"] == 107


def test_a_card_held_longer_for_its_line_says_so():
    """closing.seconds is a minimum: a longer voice line holds the card longer, and the result says so."""
    cfg = closing.resolve({"website": "a.com", "closing": CARD})
    end = closing.plan(cfg, 101, 30, 3.8)  # 0.2 + 3.8 + 0.5 s
    held = closing.hold(cfg, end, 30)
    assert held["seconds"] == 4.5 and held["set_seconds"] == 2.5
    assert held["note"] == ("closing card held 4.5 s so the voice line fits (its take is 3.8 s; closing.seconds is "
                            "2.5)")  # fmt: skip
    plain = closing.hold(cfg, closing.plan(cfg, 101, 30, 1.0), 30)
    assert plain == {"seconds": 2.5, "set_seconds": 2.5}


def _take(path, seconds):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(48000)
        t = np.arange(int(seconds * 48000)) / 48000
        w.writeframes((np.sin(2 * np.pi * 200 * t) * 8000).astype("<i2").tobytes())


def test_mix_adds_the_closing_line_after_the_story_and_no_bed(tmp_path):
    short = _short()
    _take(tmp_path / "l1.wav", 1.0)
    _take(tmp_path / f"{closing.LINE_ID}.wav", 1.0)
    tl = build_timeline(short, {"l1": 1.0})
    cfg = closing.resolve({"website": "a.com", "closing": CARD})
    end = closing.plan(cfg, tl.n_frames + 1, tl.fps, closing.take_seconds(tmp_path))
    out, _ = mix(tl, short, tmp_path, extra_bed=np.full(48000 * 20, 0.2),
                 closing=(end["n_frames"], closing.take(tmp_path), end["line_f0"]))  # fmt: skip
    assert len(out) == round((tl.n_frames + end["n_frames"]) / tl.fps * 48000)
    story = round(tl.n_frames / tl.fps * 48000)
    line = round((end["line_f0"] - 1) / tl.fps * 48000)
    assert np.abs(out[story:line]).max() == 0  # no bed over the card
    assert np.abs(out[line : line + 48000]).max() > 0.1  # the closing line
    assert np.abs(out[line + 48000 + 10 :]).max() == 0


def test_zone_warnings_find_text_where_youtube_covers_it():
    clean = np.full((H, W, 3), 230, np.uint8)
    clean[700:760, 300:700] = 20  # text in the middle
    assert closing.zone_warnings(clean) == []
    low = clean.copy()
    for x in range(100, 900, 12):  # text-like stripes in the bottom 18%
        low[1700:1760, x : x + 4] = 20
    assert any("bottom" in w for w in closing.zone_warnings(low))
    right = clean.copy()
    for y in range(400, 1200, 12):
        right[y : y + 4, 980:1060] = 20
    assert any("right" in w for w in closing.zone_warnings(right))


def test_aspect_warning():
    assert closing.aspect_warning(1080, 1920) is None and closing.aspect_warning(2160, 3840) is None
    assert "not 9:16" in closing.aspect_warning(1920, 1080)


def test_hard_rules_read_the_closing_card():
    from bsa import rules

    s = {"website": "example.com", "closing": CARD,
         "rules": [{"id": "r1", "text": "No text on screen except captions.",
                    "kind": "no_text_on_screen_except_captions"}]}  # fmt: skip
    short = _short(rules_check={"r1": "captions only"})
    _, warnings = rules.problems(short, s)
    assert any("closing card shows text" in w for w in warnings)
    assert not any("closing card" in w for w in rules.problems(_short(closing=False, rules_check={"r1": "x"}), s)[1])


def test_setup_asks_about_the_closing_card_once():
    s = copy.deepcopy(settings.DEFAULTS)
    assert "closing" in settings.missing(s)
    assert "closing" not in settings.missing({**s, "closing_asked": True})
    assert "closing" not in settings.missing({**s, "website": "a.com"})
    assert "ends on a.com" in settings.summary_line({**s, "website": "a.com"})


@pytest.mark.blender
def test_closing_card_in_blender(blender_run):
    from pathlib import Path

    result = blender_run(Path(__file__).resolve().parent / "blender" / "test_closing_card.py", timeout=600)
    assert result.returncode == 0, result.stdout + result.stderr
    for name in ("test_brand_card_from_the_website_alone", "test_user_image_fills_the_frame",
                 "test_edit_ends_on_the_closing_card",
                 "test_kit_closing_card_without_a_card_dir_uses_a_temp_folder_removed_after_the_render",
                 "test_card_renders_when_the_open_blend_is_on_another_frame", "test_a_blank_card_is_refused"):  # fmt: skip
        assert f"PASS {name}" in result.stdout


def test_the_edit_reports_and_records_a_longer_hold(tmp_path, monkeypatch):
    """BLENDER edit's closing plan carries the hold note and writes it to stills/closing.json for the final page."""
    import json
    from types import SimpleNamespace

    import bsa_blender
    from bsa.narrate import run

    cfg = closing.resolve({"website": "a.com", "closing": CARD})
    png = tmp_path / "stills" / closing.CARD_FILE
    png.parent.mkdir()
    (png.parent / closing.INFO_FILE).write_text(json.dumps({**cfg, "warnings": []}), encoding="utf-8")
    monkeypatch.setattr(bsa_blender, "_closing_card", lambda sdir, short: (cfg, png, []))
    monkeypatch.setattr(run, "takes_durations", lambda sdir, short: {})
    (tmp_path / "audio" / "vo").mkdir(parents=True)
    _take(tmp_path / "audio" / "vo" / f"{closing.LINE_ID}.wav", 3.8)
    end, warnings = bsa_blender._closing_plan(tmp_path, _short(), SimpleNamespace(n_frames=100, fps=30),
                                              tmp_path / "audio" / "mix.wav")  # fmt: skip
    assert not warnings and end["hold"]["seconds"] == 4.5 and "so the voice line fits" in end["hold"]["note"]
    info = json.loads((png.parent / closing.INFO_FILE).read_text(encoding="utf-8"))
    assert info["held_s"] == 4.5 and info["hold_note"] == end["hold"]["note"]


@pytest.fixture
def font(tmp_path):
    p = tmp_path / "card.ttf"
    p.write_bytes(build_font(string.ascii_letters + string.digits + string.punctuation + " ", advance=500))
    return p


def _logo(path, w=200, h=100):
    raw = b"".join(bytes([0]) + bytes([255]) * (4 * w) for _ in range(h))
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    path.write_bytes(bytes.fromhex("89504e470d0a1a0a") + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))  # fmt: skip
    return path


def test_kit_closing_rows_stay_clear_of_the_covered_zones(font):
    rows = closing.kit_layout({"website": "example.com", "handle": "maker"}, K, font)
    assert [s.kind for s, _ in rows] == ["text", "category", "label"]
    assert all(r.right <= W * (1 - closing.COVERED_RIGHT) and r.bottom <= H * (1 - closing.COVERED_BOTTOM)
               for _, r in rows)  # fmt: skip
    assert all(abs(r.x + r.w / 2 - W / 2) < 1 for _, r in rows)
    assert rows[0][1].y == closing.TOP_PX
    gaps = [b[1].y - a[1].bottom for a, b in itertools.pairwise(rows)]
    assert gaps == [closing.GAP_PX] * 2
    lead, site, handle = rows
    assert lead[0].fill is None and lead[0].outline is None and lead[0].runs[0].colour == KIT["palette"]["text"]
    assert lead[0].runs[0].size == 56 and lead[0].runs[0].text == "More at"
    assert site[0].fill == KIT["palette"]["accent"] and site[0].runs[0].colour == "#FFFFFF"
    assert handle[0].runs[0].text == "@maker" and handle[0].runs[0].size == 52


def test_kit_closing_shrinks_a_long_website_to_fit(font):
    rows = closing.kit_layout({"website": "a-very-long-website-name-for-a-small-shop.example.com"}, K, font)
    assert len(rows) == 2 and rows[1][0].runs[0].size < 84 and len(rows[1][0].runs) == 1
    assert rows[1][1].right <= W * (1 - closing.COVERED_RIGHT)


def test_kit_closing_with_a_logo_starts_with_the_badge(tmp_path, font):
    k = kit.kit_from({**KIT, "logo": {"file": str(_logo(tmp_path / "logo.png")), "name": "Acme"}})
    rows = closing.kit_layout({"website": "example.com", "handle": "maker"}, k, font)
    assert rows[0][0].kind == "logo" and len(rows) == 4
    assert rows[0][1].y == closing.TOP_PX and rows[1][1].y == rows[0][1].bottom + closing.GAP_PX
    assert closing.kit_layout({"website": "example.com"}, K, font)[0][0].kind == "text"  # no logo: no badge


def test_a_kit_closing_card_with_a_missing_logo_says_so_in_closing_json(tmp_path, monkeypatch):
    """The logo file moved after setup: the closing card is made without its badge and stills/closing.json (and the
    returned warnings) say so once."""
    import json
    import sys
    from types import SimpleNamespace

    import bsa_blender

    gone = tmp_path / "gone" / "logo.png"
    s = {"website": "a.com", "brand": {**KIT, "logo": {"file": str(gone), "place": "top-left"}}}
    monkeypatch.setattr(bsa_blender.settings, "load_settings", lambda: s)
    made = []
    monkeypatch.setitem(sys.modules, "bsa.blender.closing_card",
                        SimpleNamespace(make_card=lambda *a, **k: made.append(k.get("kit"))))  # fmt: skip
    monkeypatch.setitem(sys.modules, "bsa.blender.pixels", SimpleNamespace(read_png=lambda p: np.zeros((4, 4, 4))))
    monkeypatch.setattr(closing, "zone_warnings", lambda rgba: [])
    (tmp_path / "stills").mkdir()
    cfg, _, warnings = bsa_blender._closing_card(tmp_path, _short())
    assert made and made[0] is not None and cfg is not None
    want = kit.logo_missing(made[0].logo)
    assert want and warnings == [want]
    assert json.loads((tmp_path / "stills" / closing.INFO_FILE).read_text(encoding="utf-8"))["warnings"] == [want]


def test_card_seconds_and_the_stretch_warning():
    cfg = {**CARD, "seconds": 2.5}
    assert closing.card_seconds(cfg, 3.4, 30) == 4.1
    assert closing.stretch_warning(cfg, 3.4, 30) == ("the closing card will hold 4.1 s, not 2.5 s: shorten the line "
                                                    "or raise closing.seconds")  # fmt: skip
    assert closing.card_seconds(cfg, 1.0, 30) == 2.5 and closing.stretch_warning(cfg, 1.0, 30) is None
    assert closing.card_seconds(cfg, None, 30) == 2.5 and closing.stretch_warning(cfg, None, 30) is None
    assert closing.card_seconds(None, 3.4, 30) is None and closing.stretch_warning(None, 3.4, 30) is None


def test_the_stretch_warning_only_suggests_a_longer_hold_that_is_allowed():
    assert closing.MAX_S == 10.0
    cfg = {**CARD, "seconds": 2.5}
    over = closing.stretch_warning(cfg, 11.0, 30)
    assert over == "the closing card will hold 11.7 s, not 2.5 s: shorten the line"
    assert closing.stretch_warning(cfg, 9.3, 30).endswith("or raise closing.seconds")  # exactly 10 s held
    assert closing.problems(SimpleNamespace(closing={"seconds": 8})) == []
