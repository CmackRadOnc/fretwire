# Fretwire Fusion 360 Workflow

This guide takes Fretwire's deterministic CLI output into Fusion 360 while
keeping the generated reference geometry separate from hand-refined design work.

## Sketch Strategy

Build one master sketch that only contains reference geometry and named dimensions.

Use these anchors:

- Centerline
- Nut line
- Bridge line
- 12th fret line
- Neck joint line
- Body width lines
- Horn reach lines

Then build your outline sketch from those anchors instead of dimensioning the curves directly to raw numbers all over the file.

Fretwire also emits named body and headstock profile points. Those points are the bridge between a reusable parametric system and a final hand-tuned template.

## Parameter Groups

Treat your dimensions as three families:

1. Scale-critical
   - `scaleLength`
   - `neckJointFromNut`
   - `fret01` through `fretNN`

2. Ergonomic
   - `nutWidth`
   - `bridgeStringSpacing`
   - `heelWidth`

3. Visual
   - `bodyLength`
   - `lowerBout`
   - `upperBout`
   - `waistWidth`
   - `upperHornReach`
   - `lowerHornReach`

## Important Modeling Rule

Do not drive the body outline from `scaleLength` with a single full-ratio multiplier.

A Strat at `25.5"` and a P-Bass at `34"` are a useful warning:

- Scale length ratio: about `1.333`
- Body length ratio: about `1.11`
- Lower bout ratio: about `1.06`

That means real instruments do not scale uniformly. The neck and fret layout grow a lot more than the body silhouette.

## Recommended Fusion Layout

1. Create user parameters from the script output.
2. Draw a centerline and lock it.
3. Place nut, 12th fret, bridge, and neck joint construction lines using parameters.
4. Sketch the body envelope from `bodyLength`, `upperBout`, `waistWidth`, and `lowerBout`.
5. Set horn endpoints from `upperHornReach` and `lowerHornReach`.
6. Build the final splines by constraining to the envelope and horn anchors.
7. Keep pickups, bridge, and controls in a second sketch that references the same anchor lines.

## Built-In Shape Families

Body profiles:

- `strat`
- `tele`
- `offset`
- `p_bass`
- `j_bass`

Headstock profiles:

- `strat_6_inline`
- `tele_6_inline`
- `p_bass_4_inline`
- `j_bass_4_inline`

## Fastest Import Path

Fusion can import user parameters from CSV through the Parameters dialog.

1. Run the generator with CSV output.
2. In Fusion, open `Modify > Change Parameters`.
3. Click `Import Parameters`.
4. Select the generated CSV file.
5. Import the listed parameters and use those names directly in sketch dimensions.

## Master Sketch Recipe

Create one sketch named `master_layout` and keep it construction-only.

1. Draw a vertical centerline through the origin.
2. Draw horizontal construction lines for the nut, bridge, 12th fret, and neck joint.
3. Dimension the bridge line from the nut line with `scaleLength`.
4. Dimension the neck joint line from the nut line with `neckJointFromNut`.
5. If you want visible fret references, place additional construction lines using `fret01`, `fret02`, and so on.
6. Draw half-width body guide lines from the centerline for `upperBout`, `waistWidth`, and `lowerBout`.
7. Use half-values in sketch dimensions, like `lowerBout / 2`, because the body is symmetric around the centerline.
8. Add vertical or angled construction lines that mark the upper and lower horn reach.
9. Build the body perimeter on only one side with a spline constrained to those guides.
10. Mirror that half outline across the centerline.

The generated body point parameters are:

- `bodyNeckUpperX`, `bodyNeckUpperY`
- `bodyUpperHornBaseX`, `bodyUpperHornBaseY`
- `bodyUpperHornTipX`, `bodyUpperHornTipY`
- `bodyUpperBoutPeakX`, `bodyUpperBoutPeakY`
- `bodyWaistX`, `bodyWaistY`
- `bodyLowerBoutPeakX`, `bodyLowerBoutPeakY`
- `bodyTailX`, `bodyTailY`
- `bodyLowerHornX`, `bodyLowerHornY`
- `bodyNeckLowerX`, `bodyNeckLowerY`

The generated headstock point parameters are:

- `headstockNutShoulderX`, `headstockNutShoulderY`
- `headstockTransitionX`, `headstockTransitionY`
- `headstockMidX`, `headstockMidY`
- `headstockTipShoulderX`, `headstockTipShoulderY`
- `headstockCrownX`, `headstockCrownY`

Then create a second sketch named `hardware_layout`.

1. Project the nut line, bridge line, centerline, and neck joint line from `master_layout`.
2. Place neck edges from `nutWidth / 2` at the nut and `heelWidth / 2` at the heel.
3. Position bridge, pickups, and control zones from the projected reference lines.

This separation keeps the outline stable when you swap between guitar, baritone, and bass variants.

## Manual Refinement Workflow

If the final goal is a template you can send out, use two stages:

1. Use the generated points to create a clean first-pass outline.
2. Duplicate that sketch into a new `template_outline` sketch.
3. In the duplicate, hand-adjust spline fit points until the shape feels right.
4. Keep the original master sketch untouched so you still have a reusable parametric source.

## Update Loop

If you want to change the instrument:

1. Edit the JSON spec or run the script with new command-line values.
2. Export a new CSV.
3. In Fusion, import the updated CSV into the same design.
4. Let the sketch recompute.
5. Check balance visually, especially upper horn reach and waist position.

That gives you one reusable sketch structure, even though the source-of-truth values live outside Fusion.

## Send-Out Template Workflow

When you are ready to manufacture or share a template:

1. Make one final sketch that contains only the closed outline and the exact cut features you want to send out.
2. Remove helper geometry from that export sketch.
3. Save that sketch as DXF.
4. If needed, create a 1:1 drawing from the same geometry for printed templates.

## When To Override The Auto Scaling

Use manual overrides if any of these happen:

- The upper horn no longer reaches far enough for balance.
- The waist gets too tight for seated comfort.
- The lower bout becomes too wide for the instrument family you want.
- The headstock looks undersized next to a much longer neck.

In that case, override the base shape or the scaling weights rather than breaking the whole system with disconnected sketch edits.
