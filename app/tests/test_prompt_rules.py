"""The playbook's rules, as the pipeline applies them (docs/PROMPT_PLAYBOOK.md)."""
import subprocess

import prompt_rules
from conftest import make_video
from llm import instructions
from schema import Plan, Shot, TranscriptSegment
from step1_ingest import cuts_within, source_warnings
from step4_seedance import build_input, warn_cut_references


def plan(**shot):
    return Plan(job_id="j", source_url="u", shots=[Shot(index=1, start_s=0, end_s=5, **shot)])


def test_model_families():
    assert prompt_rules.family("kling-2.6-motion-control") == "motion"
    assert prompt_rules.family("wan-2.2-animate") == "motion"
    assert prompt_rules.family("wan-3.0") == "wan"
    assert prompt_rules.family("seedance-2.5") == "other"


def test_prompt_writer_gets_the_rules_for_the_chosen_model():
    wan = instructions(plan(), "wan-3.0")
    assert "Fixed shot, camera static" in wan and "rigid" in wan and "whole body" in wan
    motion = instructions(plan(), "kling-2.6-motion-control")
    assert "do not describe the choreography" in motion and "do not describe the choreography" not in wan


def test_wan_references_use_its_syntax_and_end_with_the_negative_list(settings):
    settings.revana_model = "wan-3.0"
    shot = plan(motion_prompt="pull down").shots[0]
    prompt = build_input("reference", shot, "i", "v", settings)["prompt"]
    assert "Image 1" in prompt and "Video 1" in prompt and "@" not in prompt
    assert prompt.index("pull down") < prompt.index("rigid") < prompt.index("No extra fingers")
    assert shot.motion_prompt == "pull down", "the saved prompt, and so the paid clip, stays as it was"


def test_seedance_keeps_its_syntax_and_motion_control_gets_no_extras(settings):
    settings.revana_model = "seedance-2.5"
    shot = plan(motion_prompt="studio background").shots[0]
    seedance = build_input("reference", shot, "i", "v", settings)["prompt"]
    assert "@Image1" in seedance and "rigid" in seedance and "No extra fingers" not in seedance
    settings.revana_model = "kling-2.6-motion-control"
    assert build_input("motion", shot, "i", "v", settings)["prompt"] == "studio background"


def test_cuts_inside_a_merged_shot_are_recorded_relative_to_it():
    assert cuts_within(2.0, 8.0, [(0, 2.0), (2.0, 3.5), (3.5, 8.0), (8.0, 9.0)]) == [1.5]


def test_motion_control_warns_before_buying_a_reference_with_cuts(settings):
    settings.revana_model = "kling-2.6-motion-control"
    said = []
    warn_cut_references(plan(cuts_s=[1.5]), settings, said.append)
    assert "shot 1" in said[0] and "1.5" in said[0]
    said.clear()
    warn_cut_references(plan(), settings, said.append)
    settings.revana_model = "seedance-2.5"
    warn_cut_references(plan(cuts_s=[1.5]), settings, said.append)
    assert said == []


def test_speech_in_the_source_is_pointed_out_only_while_it_would_be_kept(settings):
    talking = plan()
    talking.source_has_audio = True
    talking.transcript = [TranscriptSegment(start_s=0, end_s=1, text="hello")]
    assert any("AUDIO_MODE" in w for w in source_warnings(talking, settings))
    settings.audio_mode = "none"
    assert source_warnings(talking, settings) == []


def test_final_audio_peaks_stay_under_full_scale(tmp_path, settings):
    from step5_upscale_qa import AUDIO_FILTER

    loud = tmp_path / "loud.m4a"
    source = make_video(tmp_path / "a.mp4", seconds=1)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(source), "-vn", "-af",
                    f"volume=30dB,{AUDIO_FILTER}", str(loud)], check=True)
    report = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(loud), "-af", "volumedetect", "-f", "null", "-"],
                            capture_output=True, text=True).stderr
    peak = float(report.split("max_volume:")[1].split("dB")[0])
    assert peak <= -0.5
