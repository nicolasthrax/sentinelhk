# Claude Design prompt: deck v2 fixes

Paste everything below the line into Claude Design, in the same project as deck v2.
Attach `SentinelHK_pitch_deck_edited.pptx`. If you have prototype screenshots for
slide 6, attach those too; otherwise that item is skipped.

---

This is a small fix pass on the attached SentinelHK deck (v2). Change only what is
listed below. Keep every other slide, word, colour, icon and position exactly as it
is. Slides 1 and 9 are images: do not touch them.

Same style rules as before: Space Grotesk Bold for headings, Inter for body text,
the existing colours and footer. Do not add the words "compliant", "complies with",
"regulator-ready", "regulator-approved" or "signed", and do not say anything is
stored, hosted or kept in Hong Kong.

## 1. Slide 8: make the guidance cards readable (required)

The six rows in the "GUIDANCE IT SUPPORTS" column are too small to read on a
projector. Make the source line at least 7 pt and the bold line at least 8 pt (on
this 10-inch-wide slide). To make room, shorten the source lines to:

1. Agent identity register: `HKMA discussion paper §8`
2. Source tracking: `HKMA discussion paper §5.2`
3. Policy engine: `HKMA Supervisory Guidance, Annex A, R5 and T7`
4. Personal-data masking: `PCPD guidance · PDPO DPP4`
5. Human approval: `HKMA discussion paper §7.2`
6. Audit log: `HKMA discussion paper §7.3`

Keep the bold lines word for word. Let them wrap to two lines if needed, and give
the rows more height by tightening the space around them. The "Self-hosted/local prototype"
box and the red-team panel keep their text and numbers.

The dates move to the footnote. Replace the current footnote with:

> Sources: HKMA agentic AI discussion paper (Nov 2026; preliminary views for comment
> until 1 Feb 2027, creates no new obligations); HKMA Supervisory Guidance (Oct 2026);
> PCPD agentic AI guidance (Aug 2026). The mapping is the team's own and makes no
> compliance claim.

## 2. Slide 2: spacing (required)

The two-line footnote about the ART framework and the HKMA discussion paper sits
too close to the cards next to it. Add space between them, matching the gaps used
elsewhere on the slide. Do not shrink any text to do it.

## 3. Slide 7: one word (required)

In the comparison table, change the row "Rules mapped to HK regulations" to
"Rules mapped to HK guidance", to match slide 8.

## 4. Slide 5: title (optional, do it unless it breaks the layout)

Slide 4 now says "up to six checks per call", but slide 5's title says "five checkpoints", which
reads as a contradiction. Change the title "One request, five checkpoints." to
"One request, start to finish." Nothing else on the slide changes.

## 5. Slide 6: screenshots (only if attached)

If prototype screenshots are attached, replace the mock-up with them, remove the
"DESIGN MOCK-UP · SAMPLE DATA" badge, and caption them "Prototype screenshots ·
synthetic data". If none are attached, leave slide 6 as it is.

## 6. Export

- Export a **PDF with all fonts embedded**. This is the file we submit, so check that
  Space Grotesk and Inter both appear in its font list.
- Also export the PPTX, with fonts embedded if the export allows it.

Before exporting, check: no text is clipped or overlapping on slides 2, 5, 7 and 8;
every other slide is unchanged; the figures on slide 8 still read 78 of 78, 37 of 37
and 76 of 76.
