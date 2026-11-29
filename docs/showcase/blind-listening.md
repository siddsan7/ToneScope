# Blind guitar listening

Run this pilot with the four existing [showcase examples](README.md). Each participant judges the same four dry/processed pairs across two public Guitar-TECHS recordings by one guitarist (P3). The four excerpts include two compressor pairs and two drive pairs. The study measures the joint outcome for those specific comparisons. A claim across guitarists, recordings or other edits needs broader source coverage.

## Prepare and run

Generate a passing showcase first. Prepare one assignment per participant before collecting votes. Choose the participant count and a stopping rule in advance, and record them with the private study key.

```powershell
python scripts/blind-listening.py prepare --showcase artifacts/showcase --output artifacts/blind-listening --listeners 8
python scripts/blind-listening.py grade --key artifacts/blind-listening/private-key.json
```

Preparation checks each audition file's showcase hash, stereo PCM16 format, 48 kHz sample rate, eight-second length and nonzero signal. It measures the root mean square (RMS) across samples and channels in the actual audition files. The maximum allowed absolute RMS gap is 0.05 dB. The sample peak must stay at or below the PCM16 rounding of 0.95 full scale. These are digital checks. Perceived loudness can still differ.

Keep `private-key.json`, the preparation report and the labeled showcase with the organizer. Give each consenting listener only their assigned folder under `participants`, including the recording notice. The runner draws a fresh trial order and chooses two of the four trials for processed audio on side A. The other two use side B. Every excerpt has equal probability of appearing in each position and on each side. The private report shows realized counts, which can vary across participants. WAV filenames and ballot prompts use only trial number and A/B labels.

Open the assigned `index.html` locally. Use one device and fixed playback level throughout. Play both clips, then answer both questions. Switch sides to replay from the start. The page exports a JSON ballot with the assigned code and four answers. Ask each listener to save their ballot before closing the page. Keep participation voluntary. Record playback conditions and any deviations under the assigned code, and record non-completions separately. Keep participants and organizers from sharing clip identities or interim results during collection.

## Grade after collection

Check that each submitted file came from a distinct consenting listener who used the assigned folder and completed the protocol. The grader checks assigned codes, completeness, duplicates and valid choices. It cannot establish that votes are genuine. Pass only verified ballots and keep test ballots outside the study data.

```powershell
python scripts/blind-listening.py grade --key artifacts/blind-listening/private-key.json path/to/ballot-one.json path/to/ballot-two.json
```

A judgment wins when processed audio is chosen as less harsh and its pick attack is preferred or tied. No audible difference in harshness counts as a non-win. A preference for dry pick attack also counts as a non-win. Every judgment in each admitted ballot enters the denominator. The observed target is at least 75%. With zero ballots the score, target result and interval are null.

The report gives judgments and wins by excerpt, player and recording. It reports a two-sided 95% Hoeffding interval on the mean of independent listener win fractions, clipped to 0–1. Each complete listener contributes four judgments and has equal weight. The half-width is `sqrt(log(40) / (2 * listener_count))`. This conservative bound allows judgments within a listener to depend on each other and stays wide for a small pilot. It describes uncertainty over listeners for the fixed examples under the independence assumption. The observed threshold and the interval answer separate questions. Report the interval, completed and assigned listener counts, corpus coverage, and departures from the protocol alongside any result.
