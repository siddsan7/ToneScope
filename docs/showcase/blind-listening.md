# Blind guitar listening

Run the frozen `post-drive-tone-cut-v1` condition for the harshness metric. Both tones use 18 dB of drive at 4× oversampling. The start uses a bright 9 kHz post-drive low-pass cutoff. The edit changes only that cutoff to 4.5 kHz to reduce upper-mid energy while retaining the rest of the drive settings. Human judgments determine whether the starting tone sounds harsher and the edit preserves pick attack.

The condition uses the 0–8 and 8–16 second passages of each public Guitar-TECHS recording `P3/music_11` and `P3/music_08`. These are the four existing showcase spans rendered with the same comparison on every passage. The available licensed project archive contains one guitarist, P3. A claim across guitarists needs more players and recordings.

## Prepare and run

Generate passing renders with the existing showcase renderer and archive. Use a fresh output directory for each run. The original [showcase](README.md) remains the dry/processed demonstration and has its own study condition. Keep those ballots separate from this edit study. Choose the participant count and a stopping rule in advance. Record them with the private study key.

```powershell
python scripts/build-showcase.py --archive .tools/public-corpus/P3_music.zip --cli build/windows-dev/tonescope_cli_artefacts/Release/tonescope_cli.exe --harshness-study --output artifacts/harshness-study-render
python scripts/blind-listening.py prepare --showcase artifacts/harshness-study-render --output artifacts/blind-listening --listeners 8
python scripts/blind-listening.py grade --key artifacts/blind-listening/private-key.json
```

Preparation checks each audition file's showcase hash, stereo PCM16 format, 48 kHz sample rate, eight-second length and nonzero signal. It measures the root mean square (RMS) across samples and channels in the actual audition files. The maximum allowed absolute RMS gap is 0.05 dB. The sample peak must stay at or below the PCM16 rounding of 0.95 full scale. These are digital checks. Perceived loudness can still differ.

The render report records both settings, source spans, graph and audio hashes, 32-sample alignment, and the RMS gain and headroom applied to the playback files. Its diagnostics use the encoded playback audio. The band diagnostic samples 2–5 kHz power at 100 Hz spacing in 50 ms Hann windows every 250 ms. For attack diagnostics, the input DI supplies up to eight well-spaced energy rises per excerpt. The report gives offsets, changes in the first 15 ms of energy, and changes in the ratio of that energy to the following 45 ms. These energy rises can include events other than picked notes. The diagnostics describe the audio and have no role in scoring ballots.

Keep `private-key.json`, the preparation report and the labeled render with the organizer. Give each consenting listener only their assigned folder under `participants`, including the recording notice. The runner draws a fresh trial order and puts the edit on side A for two of the four trials. The other two use side B. Every excerpt has equal probability of appearing in each position and on each side. The private report shows realized counts, which can vary across participants. WAV filenames and ballot prompts use only trial number and A/B labels.

Open the assigned `index.html` locally. Use one device and fixed playback level throughout. Play both clips, then answer both questions. Switch sides to replay from the start. The page exports a JSON ballot with the assigned code and four answers. Ask each listener to save their ballot before closing the page. Keep participation voluntary. Record playback conditions and any deviations under the assigned code, and record non-completions separately. Keep participants and organizers from sharing clip identities or interim results during collection.

## Grade after collection

Check that each submitted file came from a distinct consenting listener who used the assigned folder and completed the protocol. The grader checks assigned codes, completeness, duplicates and valid choices. It cannot establish that votes are genuine. Pass only verified ballots and keep test ballots outside the study data.

```powershell
python scripts/blind-listening.py grade --key artifacts/blind-listening/private-key.json path/to/ballot-one.json path/to/ballot-two.json
```

A judgment wins when the edited tone is chosen as less harsh and its pick attack is preferred or tied. No audible difference in harshness counts as a non-win. A preference for the starting tone's pick attack also counts as a non-win. Every judgment in each admitted ballot enters the denominator. The observed target is at least 75%. With zero ballots the score, target result and interval are null.

The report gives judgments and wins by excerpt, player and recording. It reports a two-sided 95% Hoeffding interval on the mean of independent listener win fractions, clipped to 0–1. Each complete listener contributes four judgments and has equal weight. The half-width is `sqrt(log(40) / (2 * listener_count))`. This conservative bound allows judgments within a listener to depend on each other and stays wide for a small pilot. It describes uncertainty over listeners for the fixed examples under the independence assumption. The observed threshold and the interval answer separate questions. Report the interval, completed and assigned listener counts, corpus coverage, and departures from the protocol alongside any result.
