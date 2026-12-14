from conftest import make_video
from run import run_pipeline
from schema import load_plan
from step5_upscale_qa import probe


def test_mock_run_then_card_swap_reuses_generation(tmp_path, settings):
    src = make_video(tmp_path / "src.mp4", seconds=3)
    settings.whisper_model = ""
    final = run_pipeline(settings, source_file=src, notes="hook: Go", mock=True, progress=lambda m: None)
    info = probe(final)
    assert (info["width"], info["height"]) == (1080, 1920)
    plan = load_plan(final.parent / "plan.json")
    assert plan.mock and plan.qa_report.passed
    assert abs(info["duration_s"] - (3 + plan.brand_card.duration_s)) < 0.25
    assert {s.status for s in plan.step_status.values()} == {"done"}

    ran = []
    run_pipeline(settings, job_id=plan.job_id, card_style="card_c_kinetic_pop", mock=True, progress=ran.append)
    skipped = {m.split()[1] for m in ran if m.startswith("skip ")}
    assert skipped == {"ingest", "keyframes", "seedance"}
    after = load_plan(final.parent / "plan.json")
    assert after.brand_card.style == "card_c_kinetic_pop" and after.qa_report.passed
    assert after.plain_text_notes == "hook: Go"


def test_a_changed_input_sets_the_paid_image_aside_instead_of_deleting_it(tmp_path, settings):
    settings.whisper_model = ""
    final = run_pipeline(settings, source_file=make_video(tmp_path / "src.mp4", seconds=3), mock=True,
                         progress=lambda m: None)
    job_dir = final.parent
    paid = (job_dir / "shots/keyframe_01.png").read_bytes()
    settings.brand_heroes_dir.mkdir(parents=True, exist_ok=True)
    (settings.brand_heroes_dir / "student.png").write_bytes(b"a new character sheet")
    run_pipeline(settings, job_id=job_dir.name, mock=True, progress=lambda m: None)
    assert paid in [p.read_bytes() for p in (job_dir / "shots/previous").glob("*keyframe_01.png")]


def test_a_new_app_screenshot_redraws_the_end_card(tmp_path, settings):
    from run import _fingerprint
    from schema import Plan

    shot = tmp_path / "screen_home.png"
    shot.write_bytes(b"water 1.5L")
    plan = Plan(job_id="j", source_url="u")
    plan.brand_ui_profile.screenshots = [str(shot)]
    before = _fingerprint("hud", plan, tmp_path, settings)
    shot.write_bytes(b"water logged")
    assert _fingerprint("hud", plan, tmp_path, settings) != before
