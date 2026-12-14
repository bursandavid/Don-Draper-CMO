from config import load_settings
from schema import BrandCard


def test_google_play_is_off_until_the_app_is_live():
    assert BrandCard().placeholders.store_badges == ["App Store"]
    assert BrandCard().note == ""


def test_store_buttons_can_be_switched_on_later(tmp_path):
    from step1_ingest import card_placeholders

    settings = load_settings(env_file=None, environ={"BRAND_STORE_BADGES": "App Store, Google Play"})
    assert card_placeholders(settings, None, None).store_badges == ["App Store", "Google Play"]


def test_shots_default_to_the_billing_minimum():
    assert load_settings(env_file=None, environ={}).min_shot_s == 4.0


def test_the_env_template_loads_as_written():
    from config import ROOT

    settings = load_settings(env_file=ROOT / ".env.example", environ={})
    assert settings.brand_card_style == "card_b_3d_device_tilt"
    assert settings.flow_mode == "revana" and settings.min_shot_s == 4.0
    assert settings.brand_store_badges == "App Store" and settings.revana_api_key == ""
    assert settings.allowed_telegram_user_id is None
