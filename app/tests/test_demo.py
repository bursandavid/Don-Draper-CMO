from config import load_settings
from demo import stand_ins


def test_rehearsal_can_only_talk_to_this_computer(tmp_path):
    real = load_settings(env_file=None, environ={"REVANA_API_KEY": "sr_live_real", "GEMINI_API_KEY": "g",
                                                 "REVANA_BASE_URL": "https://api.revana.si"})
    with stand_ins(real, tmp_path) as local:
        assert local.revana_base_url.startswith("http://127.0.0.1:")
        assert "sr_live" not in local.revana_api_key
        assert not local.gemini_api_key and not local.openai_api_key and local.llm_provider == "none"
        assert local.flow_mode == "revana"
    assert real.revana_api_key == "sr_live_real"
