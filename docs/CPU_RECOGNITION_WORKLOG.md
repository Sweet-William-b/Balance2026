# CPU recognition adaptation — 2026-11-17

Base: Balance2026-fresh main f70831f. Only this repository is modified; historical engines remain untouched.
User authorizes tests, inference and measurements for this task.

## Plan
1. Inspect six videos, audio metadata and sampled frames.
2. Run current repository engine on all six; retain logs/timelines/metrics as baseline.
3. Determine actual task and independent weighing episodes without assuming nine readings or requiring speech.
4. Improve visual candidates and CPU scheduling with current-pixel OCR and complete evidence.
5. Run behavioral checks and six-video regression; compare readings and elapsed times.
6. Record limits and reproducible commands.

## Observations
- Latest engine has src/visual_candidates.py, no measurement_plan.py or --plan; do not restore old algorithm.
- New videos video.mp4 (43.94s), video (1).mp4 (226.08s), video (2).mp4 (325.84s) have NO audio streams, 324x720.
- Contact sheets in outputs/sample-review. video.mp4 includes repeated roughly 200g loads and manipulation; cannot assume a complete nine-measurement protocol.
- Longer new videos show additional weight levels, rapid unload/reload, identification cards and long loaded periods. Need denser evidence before counting repetitions.
- Shared Python .venv and OCR/ASR models will be reused by explicit environment/config paths; no copying models.

## Resume
Read this file, outputs/sample-review/inventory.json, baseline run logs, and git diff before continuing.
No accuracy or speed improvements established yet.

## Checkpoint 02:44
- Baseline batch session 26317, launcher outputs/sample-review/run_baselines.py. Keep repository engine unchanged until batch ends; subsequent baseline children read it.
- Trial source isolated at outputs/trial-engine (main.py and locator vertical_padding support). Entry main_trial.py in engine is an early unsuccessful trial, NOT production.
- Baseline short clip: zero unit-bearing readings, zero candidates; full OCR filtered integer-shaped actual LCD and tracked printed 0.0024 label.
- Current adaptation: allow large integer-shaped proposals for localization; if discovered large LCD box is integer-shaped, keep tight native-resolution crop on that track. All numeric values still from OCR, no inserted dot/unit.
- Initial adapted short clip produced 2000.05 mg and 2000.07 mg candidates (2); at final load unit only became OCR-visible around 42s, leaving under 3s before clip end. Do not claim a third confirmed stable reading or force nine.
- Reviewed screen examples show 2000.05 mg (short), 100.0006 g and 50.0003 g (video1), 100.0006 g and 2000.020 mg (video2): mixed units AND precision changes are real.
- Some exploratory runs overlapped baseline: do not use their wall time as fair speedup evidence. Serial comparison still required.
- Planned speed change: after initial 30s identity search, allow 10s global rescans when local current-pixel evidence is fresh even if IDs missing; retain immediate recovery on missing local data or scene changes. Expected-operator safety must remain intact.

## User steering — no deletions
User explicitly prohibits deleting ANY files, including temporary trials. Continue uninterrupted. Preserve all existing experiment files. Future cleanup must not remove files.

## Checkpoint 02:54 — source and running processes
- No deletions permitted. All trials retained.
- Current developed source: outputs/trial-engine/main.py, src/visual_candidates.py, config/default.yaml, tests/test_silent_video.py. NOT yet promoted to engine directory because initial baseline batch still starts subsequent children from original engine.
- Baseline launcher process 44112; session 26317. Original 295e: 9/9 speech matches. 63bb finished; inspect metrics for counts. 13d9 in progress; then new video1, video2.
- Development full new video2 session 45084, log outputs/sample-review/enhanced2-v2.log (prior enhanced2 completed with label-lock failure; retained). Updated valid-unit gate now recovers from printed labels.
- Current source includes: integer LCD localization proposals; per-track native/tight crop; same-frame gray3x / threshold2x retries when decimal/unit incomplete; reject ambiguous large undotted compact-LCD readings; retain preprocessing geometry only; 30s dense identity search then sparse rescans only with unit-bearing fresh readings; expected-operator discovery remains dense until identified.
- Candidate evidence includes source stable index, ROI/track/unit source, real OCR/window times and separation uncertainty. Candidate count never treated as number of true repetitions or accuracy.
- Original stability algorithm retained: a trial resetting on every precision change broke existing intended outlier-precision behavior. Failed alternative retained as outputs/trial-engine/src/stability_precision_trial.py. Original core checks and new unit-switch check pass.
- Source reference archived/extracted at outputs/reference-f70831f/engine/balance-baseline. Use this as immutable reference for serial speed measurements.
- New tracked batch runner engine/balance-baseline/scripts/review_corpus.py supports explicit --engine --videos --output --model-cache --asr-model; fresh output required; prints progress and incrementally writes summary.json.
- Next: finish examining new2; promote only tested main.py, visual_candidates.py, default.yaml, test_silent_video.py; run serial six-video adapted corpus after baseline finishes, then source-frame audit and fair serial reference timing. Do NOT promote experimental locator/stability trial files.

## Checkpoint 02:59 — further correctness fixes
- New2 revealed unitless printed labels can accumulate enough locator hit bonus to prevent a larger LCD proposal switching in. Trial src/display_locator.py now caps unitless persistence bonus (unitless_hit_cap=3) and removes switch hysteresis for incumbents that never had a unit. Unit-supported tracks retain original hysteresis. Added behavioral test with 12 repeated printed-label frames followed by large unitless LCD; passes alongside original core checks.
- Trial compact retries now include native color1, gray3, threshold2; preserve only chosen preprocessing/geometry per track. This lets g/mg transitions change preprocessing without reusing previous digits or units. Undotted long compact candidates are rejected with decimal_unresolved, raw rejection retained.
- Unitless exact-zero OCR on the SAME observed track may prove unloading, but NEVER becomes a measured g value. Tests cover unitless zero separator and different-track rejection.
- Candidate evidence/progress now includes visual_candidate_count and recognition_mode; end-of-video incomplete confirmation warning added. ASR events path remains intact.
- New source-frame auditor: engine/balance-baseline/scripts/audit_corpus.py; validates candidate text/unit/value/time against source timeline and renders source ROI sheets. Audit is provenance, NOT accuracy or physical event-count proof.
- Development runs overlap and have different versions: preserve them, never present their elapsed times as a fair speed benchmark.
- Promote list now also includes src/display_locator.py (unitless hit policy). Keep original stability.py. Experimental stability_precision_trial.py stays only in outputs.

## CPU tuning measurements (development-only)
- OpenCV threads 20 vs 1 on 8 repeated current-pixel ROI OCR calls: CPU about 5.6-5.9s in both; no compelling gain. Not adopted.
- Paddle threads 4/2/1/4 on 12 repeated ROI OCR calls: CPU 8.38/8.98/8.69/8.78s, wall 3.20/3.61/3.58/2.57s under background inference. No consistent benefit; keep 4. Raw records in outputs/sample-review/*threads.json.
- Full adapted corpus started via review_corpus.py, session 4332, log outputs/sample-review/adapted-corpus.log, output outputs/cpu-adapted-corpus-v1. Sources frozen at launch; DO NOT edit trial source while evaluating this corpus. Older debug runs are not acceptance evidence.
- Original baseline completed all three legacy videos: 9/9 each. This is matching-count regression evidence, not independent OCR accuracy proof.
- First short clip is roughly 2 g displayed in mg, not 200 g; early coarse contact-sheet guess was corrected by full-resolution source frames.

03:11:22 Original six-video baseline complete. Promoting tested trial source to repository engine; no files deleted.

03:11:24 Production entry core/performance/time-origin/silent-video checks passed.

## Regression found 03:13
- Adapted v1 13d9 matched 8/9, missing fifth speech measurement; original 9/9. Do NOT claim compatibility complete.
- Cause: occasional integer global OCR late in an already successful decimal track activated compact/native crop, disrupting previously working legacy ROI.
- Production and trial main now retain original crop/preprocessing on tracks with an earlier confirmed unit-bearing nonzero fractional reading. Recovery only activates for tracks not yet read successfully; once legitimately active it remains active. No filename/profile hardcoding.
- Corpus first 13d9 is v1 and requires dedicated rerun after this guard. 295e currently loaded pre-guard; examine raw compact_display flags to establish whether guard can affect it. Later children use new guard.
- finish_validation.py already promoted initial source; production main updated with guard separately. Its final v1 report must be supplemented with guarded old13 results, not silently replaced.

## ASR diagnostic and isolated visual validation
- New native 295e ASR produced 8 events while visual candidates remained 9. Raw ASR merged/misnumbered a 50g utterance. Same waveform / unchanged Whisper defaults can take different stochastic fallback paths.
- Shared baseline 9 ASR events + adapted visual stable segments/timeline => 9/9 matches. Saved 295e/common_event_visual_regression.json. This isolates VIDEO recognition; do not misreport native 8-event ASR as a missing visual reading.
- Temperature=0 / shorter VAD probe produced repeated hallucinated phrases despite 9 parsed labels. NOT adopted. Counting labels is insufficient for ASR validation; original ASR source remains untouched.
- Source now warns speech_visual_evidence_count_mismatch and completion logs always report visual candidates alongside speech matches. This is metadata/logging only, no weights/repetition numbers inferred from candidates.
- New helper src/display_strategy.py guards established unit-bearing stable fractional displays (>=1000 resolution units, configurable); idle zero noise does not disable recovery. Production and trial updated; new behavioral test passes.

## Checkpoint 03:26 — current source and validation still active
- Latest guard is PRIMARY-FIRST: every new integer-LCD proposal gets compact_probe_samples=2 attempts with original crop first. A complete nonzero fractional OCR token protects that track's working numeric preprocessing even before unit confirmation; this does NOT establish a unit or measurement. Digit count must meet current localization proposal; idle zero noise does not protect. Config compact_known_display_min_units=1000 is scale-relative.
- The earlier stable-unit guard alone was insufficient because unloading can create a new ROI track. Its full rerun outputs/cpu-legacy-guarded is retained and NOT acceptance evidence for the missing fifth measurement.
- Latest full old13 rerun: outputs/cpu-primary-first, session 23864, log outputs/sample-review/primary-first.log. It must replace old13 v1/guarded in final VIDEO regression comparisons after successful completion.
- Current production source: main.py, src/display_locator.py, src/display_strategy.py, src/visual_candidates.py, default.yaml. New tests in tests/test_silent_video.py. Current core/performance/new behavior checks pass.
- Adapted corpus log outputs/sample-review/adapted-corpus.log: old63 completed native 9/9 with 9 visual candidates; new video1 now running latest primary-first guard, then new video2, then short video.
- Old295: 9 visual candidates; shared baseline-event visual matching 9/9; native ASR produced only 8 labels due decoding variation. Do not hide this distinction.
- finish_validation.py (session 21363) will audit six-video corpus and run serial video1 reference/adapted timings. It does NOT know the later primary-first override; supplement its v1 validation_summary with latest old13 results. Ensure no other inference process is competing during final speed pair (old13 rerun should finish earlier, but verify).
- ASR parameter probe complete; repeated hallucinated phrases under deterministic decoding => no ASR changes promoted.

## FROZEN acceptance run — 03:34
- Previous versioned corpus stopped after three legacy results + video1, during early video2. Files preserved. Its metadata/algorithm variants are DEVELOPMENT evidence, not final acceptance.
- New unified frozen run: outputs/sample-review/finish_frozen.py, session 5087, log outputs/sample-review/frozen-validation.log. Waits for existing primary-first old13 rerun to end, then runs current production-source six-video corpus at outputs/cpu-final-corpus, source audit, common-event visual regression, and isolated video1 reference/adapted timing at outputs/cpu-final-speed-reference and cpu-final-speed-adapted.
- Do NOT edit frozen numerical source during this run unless an actual regression requires it.
- Faint decimal probe: original pixels at video1 145.35s show 20.0002 g; gray / CLAHE / adaptive / contrast frequently lost dot, native unsharp recovered 20.0002 g. Added sharp mode (config amount=1, sigma=1), current-pixel preprocessing only, no synthesized punctuation. This also avoids 3x image detection when native sharpen succeeds.
- Safe performance change: skip repeated full OCR of exactly the same grayscale input within one sample when that input was already fully detected; still recognize all current frames and retain recovery on geometry failure.
- New unconfirmed_tail field preserves a final observed nonzero reading separately with insufficient_stable_evidence. Never contributes to stable candidate count, never supplies an unknown unit/g value. Added behavioral checks.
- Source helper file src/display_strategy.py is now required alongside main.py. main_trial.py is an early retained diagnostic and is NOT the product entry.

03:35:06 Starting frozen production-source six-video acceptance corpus. Earlier versioned runs retained.

## Live checkpoint 03:40
Frozen corpus is serial (one main.py recognition process). Longest legacy video passed the previously missed fifth region with stable 20000.1 mg samples; complete end-to-end result still pending. Current source remains frozen. No ASR decoder changes, no stability threshold relaxation, no deletions.

## 03:45 frozen acceptance progress
- Frozen old13 complete: native 9/9, nine visual candidates, source displays match original; elapsed about 447.8s on this serial run (393.6s input). Do not compare this time with concurrent development baselines as a speed ratio.
- Verified local environment: Python 3.10.0, Intel Core i7-13650HX, 14 cores /20 logical processors. README version badge is not the measured local interpreter version.
- Frozen acceptance continues at outputs/cpu-final-corpus, followed automatically by provenance checks/common-event vision regression and serial video1 timing pair.

## 03:48
Frozen old295 also complete: native 9/9, nine visual candidates (192.0s serial elapsed). Frozen old63 now running. Source-frame audit will preserve individual lossless PNG crops in candidate_sources/ as well as overview PNG/JPG; faint decimal verification must use original pixels, not rely on lossy overview compression. Recognition source remains frozen.

## Dense source-frame flow review — 03:54
- Reviewed video1 every 1s around 100g (25–75s) and 50g (75–125s), every 2s around 20g (125–225s); source sheets hundred-flow.png/fifty-flow.png/twenty-flow.png. Long uninterrupted loaded stretches dominate: initial ~2g already loaded, then ~100g, ~50g, ~20g. Camera tilt splits some OCR platforms; do not call the fragments separate physical repetitions.
- IMPORTANT correction to early thumbnail reading: new video2 at 145s is 20000.20 mg (about 20g), NOT 2000.020 mg. At 245s it shows 2000.03 with unit temporarily not visible (about 2g only when supported by actual mg evidence). Lossless enlarged originals new2-145.png/new2-245.png retained. The primary flow is ID card / ~100g / ~20g / ~2g, not the reverse.
- Never use thumbnail guesses as ground truth or fill algorithm outputs from these approximate flow labels. Final candidate text/unit must be checked at its own actual representative timestamp.

## 03:59 visual QA
Frozen first four videos complete: legacy videos each native 9/9 and 9 candidates; new video1 has 7 stable fragments spanning initial 2000.09 mg, ~100g, ~50g, ~20g phases. Audited 34 candidate source samples against raw timeline and manually inspected all four lossless overview sheets; displayed digits and units correspond to source frames. Some fragments are continuous loaded phases split by camera/recognition gaps; not seven independent physical weighings. New video2 and short clip remain in frozen run, then serial timing pair.

04:04:32 Frozen six-video corpus and common-event visual regression passed. Starting isolated serial speed pair.

04:06:45 High-resolution branch trace confirmed: all three legacy runs used original preprocessing only; new <=400 short-side recovery gate preserves it.

04:32:31 Hard 100g section now has strict stable observed readings under unchanged 3s rules. Final full low-resolution validation follows; no provisional stability relaxation adopted.

## DELIVERY source checkpoint — 04:31
- Critical smoke with current-pixel bold-stroke preprocessing (gray 3x, 2x2 erosion) now produces strict 100.0005 g /100.0006 g stable readings in previously missed new2 100g phase. Original 3s stability gate remains unchanged. No masked/provisional stability relaxation was implemented.
- Padding width probe (160/192/256/320) showed bold3 recovered the dot at all widths; tensor-padding changes NOT adopted. Default recognition width retained.
- Latest production uses automatic low-resolution profile (input short side <=400, configurable), original high-resolution preprocessing unchanged. All three completed legacy traces have compact_display=0 throughout and native 9/9; this branch is unaffected by low-resolution-only changes.
- Same-frame cross-variant unit fusion preserves numeric digits/precision; helper tested. It does not reuse historical numbers or extend 2s unit cache.
- Current single orchestrator: outputs/sample-review/finish_delivery.py, session 78452, log delivery-validation.log. It runs full new2 at outputs/cpu-delivery-new2, short at cpu-delivery-short, common-event old regression, then isolated reference video1 at cpu-delivery-reference and latest adapted video1 at cpu-delivery-new1. These are final low-resolution artifacts; earlier folders are development evidence.
- Earlier finish_frozen /finish_resolution /finish_clean controllers and partial timing reference were stopped, files retained. Do not mix their timings with the delivery pair.
- Remaining: full new2/short, serial video1 pair, all new source PNG review, final results/report/manifest. Do not change numerical source unless a real failure occurs.

04:38:26 Full new2/short runs and old three-video shared-event regression complete. Starting single-task serial video1 timing pair; adapted run is final new1 validation.

04:46:36 All final runtime checks, source audits, shared-event legacy regression and serial timing pair complete. Update report only after checking final source PNGs.


## COMPLETE — final delivery
- All requested local CPU adaptation/validation work completed. No required inference jobs remain running.
- Actual final outputs: old three cases at outputs/cpu-final-corpus (9/9 each, high-resolution unchanged branch); new2 at outputs/cpu-delivery-new2 (8 stable fragments); short at outputs/cpu-delivery-short (2 stable + separately unconfirmed 2000.07 mg tail); new1 at outputs/cpu-delivery-new1 (7 stable fragments).
- Inspected all 44 final representative images. Provenance audits: zero failures. Old shared-event visual regression: all 9/9. Core/performance/time-origin/new low-resolution scripts passed.
- Final serial full video1 timing: reference 269.0531s -> adapted 219.2869s, 18.4968% lower elapsed; both 679 sampled frames, full-frame calls 170 ->100. One host/run pair; no cross-machine guarantee.
- Canonical result manifest: outputs/FINAL_RESULTS.json. Final report: docs/CPU_RECOGNITION_ADAPTATION.md. Do not use earlier development folders for final statistics.
- Current source is based on f70831f; changes remain local, not committed/pushed. No files were deleted after the explicit prohibition; all original resources and trials retained.
- On resume, read final report and manifest first. Do not restart or rerun completed jobs absent a new request or actual new failure.

## Source publication scope — lzx
This branch contains the completed six-video CPU adaptation. Later round-2 speed
experiments, generated outputs, videos, models and environments are excluded.
