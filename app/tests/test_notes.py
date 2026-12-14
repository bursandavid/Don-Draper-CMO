from notes import job_id_for, parse_notes


def test_plain_creative_notes_pass_through():
    parsed = parse_notes("swap the hero for a robot")
    assert parsed.creative == "swap the hero for a robot"
    assert parsed.card == {}


def test_card_style_by_flag_name_and_by_words():
    assert parse_notes("card_b_3d_device_tilt").card["style"] == "card_b_3d_device_tilt"
    assert parse_notes("use the kinetic pop card").card["style"] == "card_c_kinetic_pop"
    assert parse_notes("card: slide reveal").card["style"] == "card_a_slide_reveal"


def test_card_text_timing_and_off_switch():
    parsed = parse_notes("cta: Get MyBrand free; card headline: Train smarter; card duration 4s; card overlay")
    assert parsed.card == {"cta": "Get MyBrand free", "headline": "Train smarter",
                           "duration_s": 4.0, "mode": "overlay"}
    assert parse_notes("no card please").card == {"enabled": False}


def test_hook_is_extracted():
    assert parse_notes("hook: Stop guessing your sets").hook == "Stop guessing your sets"


def test_card_directives_do_not_change_the_job_id():
    url = "https://www.instagram.com/reel/abc/"
    assert job_id_for(url, "swap hero") == job_id_for(url, "swap hero; card_c_kinetic_pop")
    assert job_id_for(url, "swap hero") != job_id_for(url, "swap exercise")
    assert job_id_for(url, "", mock=True).startswith("mock-")
