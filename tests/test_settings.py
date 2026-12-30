import copy
import json

import pytest

from bsa import settings


def test_defaults_when_missing(bsa_home):
    s = settings.load_settings()
    assert s == settings.DEFAULTS
    assert s is not settings.DEFAULTS
    assert settings.bsa_home() == bsa_home
    assert settings.settings_path() == bsa_home / "settings.json"


def test_bsa_home_default(monkeypatch, tmp_path):
    monkeypatch.delenv("BSA_HOME", raising=False)
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    assert settings.bsa_home() == tmp_path / ".blender-shorts-agent"


def test_set_and_reload(bsa_home):
    settings.set_value("narrator.provider", "kokoro")
    settings.set_value("handle", "goinside")
    s = settings.load_settings()
    assert s["narrator"]["provider"] == "kokoro"
    assert s["narrator"]["speed"] == 1.0  # untouched defaults survive the merge
    assert s["handle"] == "goinside"
    assert not list(bsa_home.glob("*.tmp"))


def test_corrupt_file_kept_aside(bsa_home):
    settings.settings_path().write_text("{not json", encoding="utf-8")
    s = settings.load_settings()
    assert s == settings.DEFAULTS
    kept = list(bsa_home.glob("settings.corrupt-*.json"))
    assert len(kept) == 1
    assert kept[0].read_text(encoding="utf-8") == "{not json"
    assert not settings.settings_path().exists()


def test_non_object_file_is_corrupt(bsa_home):
    settings.settings_path().write_text(json.dumps([1, 2]), encoding="utf-8")
    assert settings.load_settings() == settings.DEFAULTS
    assert len(list(bsa_home.glob("settings.corrupt-*.json"))) == 1


def test_missing_lists_unanswered(bsa_home):
    s = settings.load_settings()
    assert settings.missing(s) == ["workspace", "narrator.provider", "render.engine", "brand.mode", "rules", "handle",
                                    "closing"]
    settings.set_value("rules_asked", True)  # asked: no hard rules
    settings.set_value("workspace", "C:/Videos/Shorts")
    settings.set_value("narrator.provider", "none")
    settings.set_value("render.engine", "ask-always")
    settings.set_value("brand.mode", "fresh")
    settings.set_value("handle", "")  # asked, and the user wants no handle
    settings.set_value("closing_asked", True)  # asked: no closing card
    assert settings.missing(settings.load_settings()) == []
    s = settings.set_value("render.engine", "eevee")
    assert settings.missing(s) == []
    assert "handle" in settings.missing(settings.DEFAULTS)  # None: never asked


def test_summary_empty_handle_is_no_handle():
    s = {**settings.DEFAULTS, "handle": ""}
    assert " · no handle · " in settings.summary_line(s)


def test_summary_line_exact():
    s = copy.deepcopy(settings.DEFAULTS)
    s["workspace"] = r"C:\Videos\Shorts"
    s["narrator"].update(provider="kokoro", voice="af_heart", speed=1.0)
    s["render"]["engine"] = "cycles"
    s["handle"] = "yourhandle"
    assert settings.summary_line(s) == r"Kokoro (af_heart, 1.0×) · Cycles · @yourhandle · saving to C:\Videos\Shorts"


def test_summary_line_variants():
    base = settings.DEFAULTS
    assert (
        settings.summary_line(base)
        == "narrator not set · engine not set · handle not set · saving to workspace not set"
    )
    s = {**base, "narrator": {"provider": "elevenlabs", "voice": "Callum", "speed": 1.2}}
    assert settings.summary_line(s).startswith("ElevenLabs (Callum, 1.2×) · ")
    s = {**base, "narrator": {"provider": "none", "voice": None, "speed": 1.0}, "render": {"engine": "eevee"}}
    assert settings.summary_line(s).startswith("captions only · EEVEE · ")


def test_oserror_on_read_does_not_rename(bsa_home, monkeypatch):
    import pathlib

    import pytest

    settings.set_value("handle", "goinside")
    real = pathlib.Path.read_text

    def locked(self, *a, **k):
        if self.name == "settings.json":
            raise PermissionError("locked")
        return real(self, *a, **k)

    monkeypatch.setattr(pathlib.Path, "read_text", locked)
    with pytest.raises(PermissionError):
        settings.load_settings()
    monkeypatch.setattr(pathlib.Path, "read_text", real)
    assert settings.settings_path().exists()
    assert not list(bsa_home.glob("settings.corrupt-*.json"))
    assert settings.load_settings()["handle"] == "goinside"


@pytest.mark.parametrize(
    ("key", "given", "stored"),
    [("narrator.provider", "Kokoro", "kokoro"), ("render.engine", "EEVEE", "eevee"), ("brand.mode", "Fresh", "fresh"),
     ("narrator.provider", "none", "none"), ("render.engine", "ask-always", "ask-always")],
)
def test_set_value_normalises_enums(bsa_home, key, given, stored):
    s = settings.set_value(key, settings.check_value(key, given))
    section, name = key.split(".")
    assert s[section][name] == stored


@pytest.mark.parametrize(("key", "bad"), [("narrator.provider", "elevenlab"), ("render.engine", "blender"),
                                          ("brand.mode", "mine")])
def test_unknown_enum_value_is_refused(bsa_home, key, bad):
    with pytest.raises(ValueError, match="one of") as err:
        settings.check_value(key, bad)
    assert bad in str(err.value)
    assert not settings.settings_path().exists()


def test_narrator_enum_covers_every_local_engine():
    from bsa.narrate.run import LOCAL_ENGINES

    assert {"none", "elevenlabs", "custom", *LOCAL_ENGINES} == set(settings.ENUMS["narrator.provider"])


def test_custom_enum_accepted_and_command_stays_a_string(bsa_home):
    assert settings.check_value("narrator.provider", "Custom") == "custom"
    settings.set_value("narrator.provider", "custom")
    settings.set_value("narrator.command", "tts --lines {lines} --out {out}")
    assert settings.load_settings()["narrator"]["command"] == "tts --lines {lines} --out {out}"


def test_custom_without_command_is_unanswered(bsa_home):
    s = settings.load_settings()
    s["workspace"] = "w"
    s["narrator"]["provider"] = "custom"
    assert "narrator.provider" in settings.missing(s)
    s["narrator"]["command"] = "   "
    assert "narrator.provider" in settings.missing(s)
    s["narrator"]["command"] = "mytts --out {out}"
    assert "narrator.provider" not in settings.missing(s)


def test_summary_line_for_custom_shows_tool_basename():
    base = {"workspace": "w", "render": {"engine": "cycles"}, "handle": None}
    s = {**base, "narrator": {"provider": "custom", "command": r'"C:\Tools\my tts\speak.exe" --out {out}'}}
    assert settings.summary_line(s).startswith("your voice tool (speak) · ")
    s["narrator"]["command"] = "/usr/bin/mytts --out {out}"
    assert settings.summary_line(s).startswith("your voice tool (mytts) · ")


def test_summary_unanswered_engine_and_handle_vs_answered():
    s = copy.deepcopy(settings.DEFAULTS)
    line = settings.summary_line(s)
    assert "engine not set" in line and "handle not set" in line
    s["render"]["engine"], s["handle"] = "ask-always", ""
    line = settings.summary_line(s)
    assert "engine: ask each time" in line and " · no handle · " in line


@pytest.mark.parametrize(
    ("command", "voice", "label", "shown"),
    [
        (r'"C:\Py\python.exe" -m chatterbox_cli --model chatterbox --voice {voice} --out {out}', "emma", None,
         "chatterbox · emma"),
        ("python tts.py --model kokoro-v1 --out {out}", None, None, "kokoro-v1"),
        ("python3 tts.py --voice=anna --out {out}", None, None, "anna"),
        ("python -m tts speak --lines {lines} --out {out}", None, None, "tts"),
        (r'"C:\Program Files\Python\python.exe" "D:\my tools\adapter.py" {lines} {out}', None, None, "adapter"),
        ("uv run --project C:/x speak.py {lines}", None, None, "speak"),
        ("python -m tts --out {out}", "emma", "chatterbox · emma", "chatterbox · emma"),
    ],
)
def test_custom_voice_summary_names_the_tool_not_the_interpreter(command, voice, label, shown):
    s = {"workspace": "w", "render": {"engine": "cycles"}, "handle": "",
         "narrator": {"provider": "custom", "command": command, "voice": voice, "label": label}}
    assert settings.summary_line(s).startswith(f"your voice tool ({shown}) · ")


def test_end_card_line_default():
    assert settings.DEFAULTS["end_card"] == "Follow for more"
    assert settings.DEFAULTS["narrator"]["label"] is None


def test_has_end_card_only_with_a_handle():
    assert not settings.has_end_card({"handle": None}) and not settings.has_end_card({"handle": ""})
    assert not settings.has_end_card({"handle": "@"}) and settings.has_end_card({"handle": "me"})


def test_a_short_end_card_overrides_the_setting():
    from bsa.short import Short

    s = {"handle": "me", "end_card": "Follow for more"}
    plain = Short(slug="t", title="T", length_s=10)
    assert settings.end_card(s, plain) == {"handle": "me", "text": "Follow for more", "second": None}
    assert settings.end_card({"handle": "me"}, None)["text"] == "Follow for more"  # the default line
    own = Short(slug="t", title="T", length_s=10, end_card={"text": "Play with it", "second": "example.com"})
    assert settings.end_card(s, own) == {"handle": "me", "text": "Play with it", "second": "example.com"}
    assert settings.end_card(s, Short(slug="t", title="T", length_s=10, end_card="Mine"))["text"] == "Mine"
    assert settings.end_card(s, Short(slug="t", title="T", length_s=10, end_card={"text": ""}))["text"] is None
    nobody = {"handle": ""}
    assert not settings.has_end_card(nobody, plain)
    assert settings.end_card(nobody, plain) == {"handle": None, "text": None, "second": None}  # no handle: no card
    assert settings.has_end_card(nobody, own)  # the short's own card shows without a handle
    assert settings.end_card(nobody, own) == {"handle": None, "text": "Play with it", "second": "example.com"}


def test_post_format_is_validated_when_set():
    import pytest

    with pytest.raises(ValueError):
        settings.check_value("post_format", {"title_style": "shout"})
    with pytest.raises(ValueError):
        settings.check_value("post_format", {"bogus": 1})
    with pytest.raises(ValueError):
        settings.check_value("post_format.title_style", "shout")
    link = {"link_line": "Watch more: {link}"}
    assert settings.check_value("post_format", link) == link
    assert settings.check_value("post_format.title_suffix", " #shorts") == " #shorts"
    assert settings.DEFAULTS["post_format"] == {} and settings.DEFAULTS["post_format_asked"] is False


def test_brand_kit_keys_are_checked_through_the_kit():
    assert settings.check_value("brand.style", "Flat") == "toon"
    with pytest.raises(ValueError, match="from 0 to 24"):
        settings.check_value("brand.shadow_px", 30)
    assert settings.check_value("brand.material", "glossy toy") == "glossy toy"  # prose passes
    assert settings.check_value("brand.mode", "Brand") == "brand"


def test_caption_colours_take_6_or_8_hex_digits_without_a_style():
    assert settings.check_value("brand.caption.box", "#14161a99") == "#14161A99"
    assert settings.check_value("brand.caption.color", "#FFFFFF") == "#FFFFFF"
    assert settings.check_value("brand.caption", {"box": "#14161A99"}) == {"box": "#14161A99"}
    with pytest.raises(ValueError, match="brand.caption.box"):
        settings.check_value("brand.caption.box", "#14161A9")
    with pytest.raises(ValueError, match="brand.palette.accent"):
        settings.check_value("brand.palette.accent", "#7A4CE080")  # palette colours stay 6 digits


def test_setting_the_whole_brand_merges_into_the_stored_one_and_checks_every_key():
    with pytest.raises(ValueError, match="brand.mode"):
        settings.check_value("brand", {"mode": "loud"})
    with pytest.raises(ValueError, match="brand.exposure"):
        settings.check_value("brand", {"exposure": "bright"})
    assert settings.check_value("brand", {"mode": "Brand", "exposure": "0.3", "style": "flat"}) == {
        "mode": "brand", "exposure": 0.3, "style": "toon"}  # fmt: skip


def test_take_mode_and_lead_in_settings():
    assert settings.check_value("narrator.take_mode", "Paragraph") == "paragraph"
    with pytest.raises(ValueError, match="line, paragraph"):
        settings.check_value("narrator.take_mode", "fast")
    for bad in (1.5, -0.1, "soon"):
        with pytest.raises(ValueError, match="narrator.lead_in must be seconds from 0 to 1"):
            settings.check_value("narrator.lead_in", bad)
    v = settings.check_value("narrator.lead_in", 0.3)
    assert v == 0.3 and isinstance(v, float)
    assert settings.check_value("narrator.lead_in", 1) == 1.0
    assert settings.DEFAULTS["narrator"]["take_mode"] == "line" and settings.DEFAULTS["narrator"]["lead_in"] == 0.0


def test_narrator_params_values_are_numbers():
    assert settings.DEFAULTS["narrator"]["params"] == {}
    assert settings.check_value("narrator.params", {"temperature": 1}) == {"temperature": 1.0}
    assert settings.check_value("narrator.params.temperature", 0.7) == 0.7
    assert settings.check_value("narrator.params.temperature", None) is None  # removes the key
    for path, bad in (("narrator.params", [0.7]), ("narrator.params", {"temperature": "hot"}),
                      ("narrator.params.temperature", True), ("narrator.params.temperature", float("inf"))):  # fmt: skip
        with pytest.raises(ValueError, match="narrator.params"):
            settings.check_value(path, bad)


def test_narrator_params_problems_follow_the_provider():
    s = copy.deepcopy(settings.DEFAULTS)
    assert settings.narrator_problems(s) == []
    s["narrator"].update(provider="chatterbox", params={"exaggeration": 0.6})
    assert settings.narrator_problems(s) == []
    s["narrator"]["params"] = {"pitch": 1.0}
    assert "exaggeration, cfg_weight, temperature" in settings.narrator_problems(s)[0]
    s["narrator"]["params"] = {"exaggeration": 9.0}
    assert "0.25 to 2" in settings.narrator_problems(s)[0]
    s["narrator"].update(provider="kokoro", params={"temperature": 0.5})
    assert "kokoro takes no engine parameters" in settings.narrator_problems(s)[0]


def test_set_value_removes_a_narrator_param_set_to_null(bsa_home):
    settings.set_value("narrator.params.temperature", 0.7)
    assert settings.load_settings()["narrator"]["params"] == {"temperature": 0.7}
    settings.set_value("narrator.params.temperature", None)
    assert settings.load_settings()["narrator"]["params"] == {}


def test_sound_settings_default_validate_and_off_switch(bsa_home):
    s = settings.load_settings()
    assert settings.room_db(s) == -50.0 and settings.reverb_on(s) is True
    assert settings.check_value("sound.room_db", "-45") == -45.0
    assert settings.check_value("sound.room_db", None) is None
    for bad in (-10, -90, "loud", True):
        with pytest.raises(ValueError, match="sound.room_db"):
            settings.check_value("sound.room_db", bad)
    assert settings.check_value("sound.reverb", False) is False
    with pytest.raises(ValueError, match="true or false"):
        settings.check_value("sound.reverb", "off")
    off = settings.set_value("sound.room_db", None)  # null turns the floor off and survives a reload
    assert settings.room_db(off) is None and settings.room_db(settings.load_settings()) is None
    assert settings.reverb_on({"sound": {"reverb": "maybe"}}) is True  # unusable values fall back to the defaults
    assert settings.room_db({"sound": {"room_db": 5}}) == -50.0


def test_sound_balance_settings_default_check_and_fall_back(bsa_home):
    from bsa.audio import mix

    s = settings.load_settings()
    assert (settings.effects_db(s), settings.duck_db(s), settings.room_clip(s)) == (-23.0, -10.0, None)
    assert (mix.BED_DBFS, mix.DUCK_DB) == (settings.DEFAULTS["sound"]["effects_db"],
                                           settings.DEFAULTS["sound"]["duck_db"])  # fmt: skip
    assert settings.check_value("sound.effects_db", "-20") == -20.0
    assert settings.check_value("sound.duck_db", 0) == 0.0
    assert settings.check_value("sound.room_clip", " workshop ") == "workshop"
    for empty in (None, "", "null", "None"):
        assert settings.check_value("sound.room_clip", empty) is None
    for key, bad in [("effects_db", -51), ("effects_db", -14), ("effects_db", None), ("effects_db", "loud"),
                     ("effects_db", True), ("duck_db", -31), ("duck_db", 1), ("duck_db", None),
                     ("room_clip", 5), ("room_clip", True), ("room_clip", ["a"])]:  # fmt: skip
        with pytest.raises(ValueError, match=f"sound.{key}"):
            settings.check_value(f"sound.{key}", bad)
    with pytest.raises(ValueError, match="sound must be an object"):
        settings.check_value("sound", {"loud": 1})
    # hand edits: the default is used, and said once, never a crash
    bad = {"sound": {"effects_db": "x", "duck_db": 9, "room_clip": 3}}
    assert (settings.effects_db(bad), settings.duck_db(bad), settings.room_clip(bad)) == (-23.0, -10.0, None)
    assert [p.split()[0] for p in settings.sound_problems(bad)] == ["sound.effects_db", "sound.duck_db",
                                                                   "sound.room_clip"]  # fmt: skip
    assert settings.sound_problems(s) == [] and settings.sound_problems({"sound": {"room_db": -40}}) == []
    assert settings.sound_problems({"sound": None}) == [] and settings.effects_db({"sound": None}) == -23.0
    assert settings.sound_stamp({}) == {"effects_db": -23.0, "duck_db": -10.0, "room_clip": None}
