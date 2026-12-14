# MyBrand AI fitness video playbook

Read this before choosing a model, writing a prompt or approving a finished video.
Researched 2026-12-13. Models change fast: recheck a source before relying on an exact limit.

**Tags:** `[user]` the owner's instruction · `[official]` the maker's or a standards body's page ·
`[study]` research · `[community]` third-party, unconfirmed · `[default]` our own starting value,
not yet measured.

**When rules clash:** user > measured reference video > official > study > community > default.

## 1. Standing rules

- U1 `[user]` Remake the reference exactly; change only the characters and the branding.
- U2 `[user]` Keep the muscle labels. The muscle inset shows OUR character, zoomed and tinted.
- U3 `[user]` Add no banners or hooks of our own unless asked.
- U4 `[user]` State the price and get a yes before buying anything. Quotes are free.

Sections 6 and 7 apply to videos we design ourselves. In an exact remake, U1 wins.

## 2. Choose the method

| Need | Method | Watch out for |
|---|---|---|
| Our character does their exact movement | Motion control (Kling 2.6 / 3.0) | Single continuous shot, locked camera |
| Restage their whole clip with our people | Nemesis / Nemesis Lite (Revana) | **Never tested here.** Lite is "less faithful on faces and fine detail" |
| New shot guided by a clip | Wan 3.0 or Seedance 2.5 with reference video | Less exact than motion control |
| Start from a picture only | First frame | Movement comes from words alone: weakest for exercise form |


## 3. Reference clip (motion control) `[official: Kling]`

- R1 One continuous shot, no cuts, no camera movement. Cuts or camera moves can truncate the output.
- R2 One person, whole body and head visible and unobstructed. With several, the largest is animated.
- R3 Steady, moderate speed, wide movement, little travel across the frame.
- R4 3 to 30 s. Short edge at least 340 px, long edge at most 3850 px.
- R5 Fast or complex movement can give a shorter output than the input; credits are not refunded.

## 4. Character picture / keyframe

- K1 `[owner]` Same framing and pose as the performer (full body to full body), but the body is our
  character's, from its sheet, never the performer's. Kling prefers matching proportions; the owner's
  cast comes first.
- K2 `[official: Kling]` Whole body and head visible; leave empty room for the movement.
- K3 `[official: Kling]` Real or lightly stylized humanoids work best; unusual proportions are a risk.
- K4 `[official: Kling 3.0]` Face binding holds the face only, not clothes, cap or props.
- K5 `[default]` Before paying for video, inspect the keyframe: both hands on the bar, five fingers,
  bar straight and level, cable attached to the bar, feet and seat consistent, no text or logos.
- K6 `[user]` Use only the approved cast and its sheets: `assets/heroes/CAST.md`.

## 5. Writing the prompt

**All image-to-video** `[official: Google, Alibaba]` The picture already sets subject, scene and style.
Write what MOVES and what the camera does; do not re-describe the picture.

- P1 One shot, one main action, one clear end state.
- P2 Say the camera explicitly. Locked: `Fixed shot, camera static, position unchanged.`
- P3 Give every reference one job, and say what NOT to take from it.
- P4 Name the movement in body terms (start, path, end, return), not only the exercise name.
- P5 `[default]` Change one thing per retry and write down which, or a retry teaches nothing.

### Kling motion control `[official]`
The clip supplies the movement. The prompt is for background and other details, not choreography.
Orientation "matches video" (default) copies the clip's camera; "matches image" lets the prompt
set the camera but is limited to 10 s `[community]`.

### Wan 3.0 `[official]`
`[Overall] + [Reference: Image N / Video N] + [Shot N (start-end s): subject, scene, motion, look]
+ [Sound] + [Style] + [Negative list]`

- References are written `Image 1`, `Video 1` (no `@`), numbered by upload order per type.
- Timed segments run end to end, 2-5 s each.
- Motion only: `use Video 1 only as a motion reference; do not inherit its character appearance.`
- Swap: `Replace the <person> in Video 1 with the person in Image 1, keeping the action,
  trajectory and scene unchanged.`
- The negative list goes last and holds only what you do not want.

Template:
```
One continuous shot. Fixed shot, camera static, position unchanged.
Image 1 is the athlete: keep face, cap, mask, body, clothing and shoes unchanged.
Use Video 1 only as a motion reference; do not inherit its character appearance.
Shot 1 [0-4s]: seated lat pulldown seen from behind. Arms long overhead, shoulder blades pull
down first, elbows drive down toward the sides, bar stops at upper chest, slow return to long arms.
The bar stays one straight rigid bar, level, both hands never leave it.
No dialogue. No subtitles. No watermark. No extra fingers. No bending bar. No camera movement.
```

### Seedance 2.5 `[community: summaries of ByteDance's guide]`
`Subject + Action + Scene + Style + Camera + Audio`; only subject and action are required.

- References are `@Image 1`, `@Video 1`. Images define appearance, video defines motion or camera.
- Exclusions are plain sentences: "Do not use its background."
- `[official: Revana]` An exact first frame (`image_url`) cannot be combined with reference media.

## 6. Exercise form

Check form on the reference and on the output. Add a block per exercise before first making it.

### Lat pulldown `[official: ACE]`
- Thigh pad snug on the thighs; low back not arched; head in line with the spine.
- Lean back slightly, at most 30 degrees, and do not lean further during the pull.
- Shoulder blades go down first, then elbows drive down toward the sides.
- Bar to upper or mid chest; stop when elbows would start moving back.
- Return slowly to straight elbows.
- ACE gives no grip width. `[study]` Results on grip width are mixed; one 2010 study found a
  pronated (overhand) grip worked the lats more than underhand.

**Claim check:** a "five grips, five muscles" video states more than that research supports.
Show which muscle is highlighted; avoid promising that a grip isolates it.

## 7. Graphics, motion and attention (videos we design)

- G1 `[study: Mayer]` Label and highlight appear at the same moment as the movement they explain.
- G2 `[study: Mayer]` Point at the thing that matters; remove anything that does not teach.
- G3 `[official: TikTok]` State what the video is about in the first 3 s; hook within 6 s.
- G4 `[official: TikTok]` About 5-10 words per second of text at most. End with one clear action.
- G5 `[official: W3C]` Never flash more than 3 times in a second.
- G6 `[community]` Keep our text clear of the app's buttons: 240 px top, 660 px bottom, 120 px sides
  at 1080x1920. Sources disagree; TikTok's downloadable template is the authority.
- G7 `[measured]` Graphic timing depends on the style: use the rules for that style in
  [style-study/STYLE_STUDY.md](style-study/STYLE_STUDY.md), not one default.

## 8. Sound and export

- 1080x1920, H.264 MP4, AAC. `[community]` About -14 LUFS, true peak -1 dBTP.
- No licensed or copied music.

## 9. Before buying

1. Reference passes R1-R5 (for motion control).
2. Keyframe passes K1-K5.
3. Prompt follows the chosen model's section.
4. Free quote taken; price told; yes received.

## 10. Before showing a finished video

Step through frames, not just playback:
1. Bar straight, level, rigid; hands on it in every frame.
2. Rep matches the reference and section 6.
3. Same character throughout; hands and face clean.
4. Every graphic of the reference present, same timing and place; inset shows our character.
5. No leftover logo, handle, watermark or original athlete.
6. Say plainly what failed or was not checked.

## 11. What the pipeline does by itself

`prompt_rules.py` holds the automatic part; change it together with this file.

- The prompt writer gets the keyframe rules and the movement rules for the chosen model (K1-K3, P1-P4).
  For motion control it is told to leave out choreography.
- At sending time Wan gets `Image 1` / `Video 1` and a negative list; Wan and Seedance get the rigid-bar line.
- Motion control: warns when a shot has cuts inside it (R1). It does not block or split the shot.
- Warns when the source seems to have speech that the final would keep.
- Limits audio peaks in the final.
- Prompts of jobs already ingested are not rewritten. A new job gets the new rules.

**Still by hand:** keyframe inspection (K5), bar and form check, graphic timing (section 10 and the
style study). Nothing here has been tried in a paid generation yet.

## Sources

Opened and read: Kling guide, Wan guide, Segmind, Revana (in part), ACE, TikTok best practices, W3C.
Seen only as search summaries, so weaker: Google, EMG studies, Mayer, safe zone, loudness.

- Kling: [motion control guide](https://kling.ai/quickstart/motion-control-user-guide)
- Alibaba: [Wan 3.0 prompt guide](https://www.alibabacloud.com/help/en/model-studio/wan3-video-generation-prompt-guide)
- Google: [Veo best practices](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/video/best-practice)
- Seedance (third party): [Segmind summary](https://blog.segmind.com/the-official-seedance-2-5-prompt-guide-bytedances-six-part-formula-explained-with-examples/)
- Revana: [API guide](https://revana.si/llms-full.txt) (read in part)
- ACE: [seated lat pulldown](https://www.acefitness.org/resources/everyone/exercise-library/158/seated-lat-pulldown/)
- EMG: [grip width and forearm orientation, 2010](https://pure.psu.edu/en/publications/grip-width-and-forearm-orientation-effects-on-muscle-activity-dur/),
  [grip variations](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC12452428/)
- Mayer: [research-based principles](https://www.unh.edu/teaching-learning-resource-hub/sites/default/files/media/2023-06/itow-research-based-principles-for-designing-multimedia-instruction-mayer.pdf)
- TikTok: [creative best practices](https://ads.tiktok.com/help/article/creative-best-practices),
  [a third-party safe zone guide](https://yosefk.me/blog/tiktok-safe-zone/) (G6 figures not traced to one page)
- W3C: [three flashes](https://www.w3.org/WAI/WCAG22/Understanding/three-flashes-or-below-threshold.html)
- Loudness (third party): [OpenClip](https://openclip.app/learn/loudness-standard)
