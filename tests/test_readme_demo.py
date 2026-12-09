from pathlib import Path

from streamlit.testing.v1 import AppTest

from clicomap.assistant import provider


APP = Path(__file__).resolve().parents[1] / "clicomap/app.py"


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
