import tomllib
from pathlib import Path

from streamlit.testing.v1 import AppTest

from clicomap.assistant import provider


APP = Path(__file__).resolve().parents[1] / "clicomap/app.py"


def test_demo_native_tables_and_examples_have_readable_light_colors():
    # The native grid paints its own canvas, independently of the page CSS.
    config = APP.parents[1] / ".streamlit/config.toml"
    theme = tomllib.loads(config.read_text(encoding="utf-8"))["theme"]
    assert theme["base"] == "light"

    def luminance(key):
        rgb = bytes.fromhex(theme[key].removeprefix("#"))
        channels = (value / 255 for value in rgb)
        linear = (v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4 for v in channels)
        return sum(c * w for c, w in zip(linear, (.2126, .7152, .0722), strict=True))

    for surface, text in (
        ("backgroundColor", "textColor"),
        ("dataframeHeaderBackgroundColor", "textColor"),
        ("codeBackgroundColor", "codeTextColor"),
    ):
        assert (luminance(surface) + .05) / (luminance(text) + .05) >= 4.5, surface


def test_readme_voc_demo_runs_without_credentials(monkeypatch, tmp_path):
    for setting in (
        "GROQ_API_KEY", "OPENAI_API_KEY", "XAI_API_KEY", "CLICOMAP_ASSISTANT_BASE_URL",
        "CLICOMAP_ASSISTANT_MODEL", "CLICOMAP_ASSISTANT_PROTOCOL", "CLICOMAP_DATA_ROOT",
    ):
        monkeypatch.delenv(setting, raising=False)
    monkeypatch.setattr(provider, "LOCAL_CONFIG_PATH", tmp_path / "assistant.local.json")
    monkeypatch.setenv("CLICOMAP_OUTPUT_ROOT", str(tmp_path / "output"))

    app = AppTest.from_file(str(APP), default_timeout=60).run()
    assert not app.exception
    assert app.session_state["assistant_llm_connection"] is None

    steps = (
        ("VOC 용제 기준 사용량 1,000L, 대안 사용량 1,200L, 기준 함유량 300g/L, 대안 함유량 100g/L.", None),
        ("기준과 대안 모두 공기배출분율 80%로 계산해줘.", 144),
        ("대안 사용량을 900L로 바꿔줘.", 168),
    )
    for question, expected_reduction in steps:
        app.chat_input(key="cw_message").set_value(question).run()
        assert not app.exception
        state = app.session_state["cw_state"]
        assert state["route"] == "voc"
        result = state["result"]["document"]["result"]
        assert result["conditional_air_voc_change_kg"] == expected_reduction

    app.button(key="cw_nav_model").click().run()
    assert not app.exception
    record = next(node.proto.body for node in app.get("html") if "cw-calculation-record" in node.proto.body)
    assert "168" in record
