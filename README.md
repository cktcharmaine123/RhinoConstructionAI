# Rhino + DeepSeek drawing interpreter

Rhino 8 Python 3 tool for interpreting traced drawings as three candidate solids. No web app, database, or Python package installation is needed. Save chosen geometry and its interpretation in the normal .3dm document.

## Open in Rhino

1. Save **all six runtime files together**: `rhino_ai_modeler.py`, `deepseek_bridge.py`, `rhino_arch.py`, `arch_geometry.py`, `tracing_fit.py`, and `smooth_arch.py`. Replace the older files with these versions; do not mix old and new copies.
2. In Rhino 8, open **ScriptEditor**, open `rhino_ai_modeler.py`, and use Python 3 (not IronPython).
3. Run the script. The startup message must show **2026.11.27-smooth-reference-3**, the tool folder, and the smooth six-surface arch builder. Each run reloads the five helpers from this exact folder instead of reusing session-cached helpers. If the message is absent, an older main script is still running. All six files must be updated; replacing only the main script is insufficient. It asks for your DeepSeek key if `DEEPSEEK_API_KEY` is not configured for the Rhino process. This prompt is **not masked** and may appear in Rhino's command history; use the environment variable on private/shared workstations. The tool never saves the key in a document or file.
4. Approve sending sampled curves and notes to DeepSeek. Each generation is a paid API request; do not share confidential drawings without permission.
5. Choose **NonUniformArch** for the illustrated arch, or **General** for the earlier unconstrained interpretation workflow.

The model defaults to `deepseek-flash`; `DEEPSEEK_MODEL` can select another JSON-output-compatible DeepSeek model. Requests go only to the fixed official DeepSeek address. AI-generated code is never executed.

## Keep both drawings flat

Set the document units and scale both views to actual dimensions first. Plan and elevation may remain flat in Rhino's Top view, side by side. You do not need to position the elevation vertically in 3D or physically align the two views.

After selecting each view, make three reference clicks **in that drawing's plane**:

- **Origin:** the same physical reference in both views, for example the leftmost outer front foot at the spring line.
- **Rightward width:** a point along positive width X in both drawings.
- **Depth or height:** a point toward the back in the plan, or upward on the flat elevation drawing. For elevation, this is *drawn height*, not a point raised in Rhino's world Z.

Direction picks establish orientation, not scale. A width of 100 units in the plan must also measure 100 units in the elevation. Positive plan depth points toward the rear; this can be downward on the screen if the plan is drawn that way. Use object snaps and perpendicular reference directions.

## Non-uniform arch: the supplied example

The clarified drawing is interpreted as follows:

- Largest elevation arc: **front outer edge**.
- Middle arc: **front opening edge**.
- Smallest, shifted arc: **rear opening edge**, seen through the opening.
- The filled pink band between the first two arcs is the front face.
- Two plan outlines define the left and right feet; the left inner side may be slanted while the right side remains straight.
- The hidden rear outer edge is not traced and must be inferred.

### Input steps

1. In the plan, **Join** each foot's boundary lines into its own closed four-sided polyline. Do not join the two feet together. Front and rear edges should run approximately along the plan width direction; small tilts are fitted before modeling. Side edges may be deliberately slanted. Curved or stepped footprints are rejected instead of silently replaced by rectangles.
2. Select the plan outlines and make the plan reference clicks.
3. Select all three elevation arcs and make the elevation reference clicks.
4. The script then asks you to identify the largest/front outer arc, middle/front opening arc, and smallest/rear opening arc individually. Choose from the elevation curves already selected.
5. Select the left and right closed foot outlines from the plan curves already selected.
6. Choose whether to record historical divisions **11, 12, 13, 14**. If Yes, snap to those four intersections in order on each of the three original arcs; the beginning and end are recorded automatically. These are actual on-curve reference locations, not the control polygon's handles. Their coordinates and arc-length fractions are labeled and sent to DeepSeek as corresponding evidence, not hard constraints or a verified historical construction method.
7. Review and approve the interpreted outlines, then add optional guide groups and enter notes.

The three arcs must be separate open curves with ends approximately on a common horizontal spring line. Front arc endpoints should correspond to front foot corners; the rear opening endpoints should correspond to rear inner foot corners. Small mismatches are fitted using working copies, never by editing the original curves.

### Adjustable tracing tolerance and visual review

After selecting the boundaries, choose a movement allowance (default **1%**) and an angular allowance (default **2 degrees**). Movement is measured relative to each foot's largest corner-to-corner distance; arc registration is measured relative to overall arch width. Rhino's document precision still governs collapsed or crossing geometry, separately from these drawing allowances.

The fitting step identifies the front/rear corner pairs, levels their depth coordinates, aligns the two front edges, and retains the foot corners' width coordinates so a deliberate slanted side remains slanted. Arc endpoint corrections blend along each sampled curve to meet the fitted foot corners and common spring height. This adjusts working geometry, not merely the acceptance check.

Orange interpreted outlines and labels appear over the original plan/elevation for comparison, even if no correction was necessary. The output panel reports each correction's maximum movement, percentage, and edge tilt. Choose **Use** to proceed and retain the interpreted curves, or **Cancel** to stop and remove only the unapproved review copies. Approved orange curves and labels remain on a separate `AI Interpreted Curves` layer. Selected original plan/elevation curves remain geometrically unchanged and are organized on a cyan `AI Inputs` layer; this changes their layer and display color, not their shape. Hide either layer in Rhino's Layers panel to compare the two sets. Approved curves remain even if you later discard the solids or an API request fails. Adjustments above your selected allowance require a separate explicit approval. Changes over 10% or 10 degrees, ambiguous footprints, crossings, and collapsed shapes remain rejected rather than guessed.

DeepSeek receives the original samples, fitted outlines, tolerance settings, adjustment report, and your notes. It must explicitly assess the fit before returning three options. It can accept or reject the proposed fit, but cannot silently change approved boundaries. A rejection is shown without an automatic extra paid request; revise the notes or tolerance and rerun if needed.

### What the three alternatives change

All options retain the sampled front outer edge, front opening edge, rear opening edge, and straight foot sides. DeepSeek returns only bounded interpretation parameters, not arbitrary geometry:

- Hidden rear crown thickness relative to the front (0.65–1.5).
- How the arch changes through depth (0.75–1.5 transition parameter).

The hidden rear outer arc is inferred by transporting the front thickness relative to the rear opening, blending its crown thickness, and meeting the rear outer foot corners. Rear depth between the two foot plans is interpolated; it is an assumption rather than a measured rear surface. The rear exterior may be non-circular and the rear face may be nonplanar.

The arch opening is preserved by constructing the front/rear bands and connecting their inner and outer surfaces. The updated arch path builds **six continuous surfaces**: outside, opening, front band, rear band, and two ends. It fits smooth profiles through the existing samples, lofts the outside/opening, and uses their actual boundary edges to construct the remaining faces before joining one closed solid. It no longer converts a triangular shell into thousands of small faces, and there is no automatic faceted fallback if smooth construction fails.

Approved outlines first reuse the original NURBS degree, control points, weights, and knots when their geometry still agrees with the fitted samples within document tolerance. This includes six-control-point traces; the tool does not force them to become 65-point polylines. When adjustments prevent reuse, it tries an analytic arc, then a cubic smooth fit rebuilt with 6, 8, 12, 16, 24, or 32 control points, choosing the first fit that passes sample and dense deviation checks. If a low-point fit cannot meet precision, it retains the denser smooth curve and reports that limitation rather than silently distorting the outline. Six control points are therefore a preference, not a forced requirement. Foot plans remain polylines because they intentionally have straight sides.

The smooth builder also reuses the approved native front profiles (and the rear opening when its depth is planar) where they agree with the model samples. Intermediate and nonplanar profiles are smooth approximations. The original curves remain unchanged. Model sampling is independent of curve control-point count and solid face count. Smooth interpolation can deviate between samples and requires Rhino inspection. Visible isocurves or rendering tessellation may still appear in the viewport; these are distinct from the old model's thousands of triangular Brep faces.

**Exterior height remains flexible.** Rear thickness and transitions still influence the inferred crown; no constant-height constraint is imposed. A curved edge in a detached historical figure is evidence to assess, not proof of varying exterior height: an oblique section through a curved surface may also have a curved edge.

Revision requests can change only the uncertain thickness/transition parameters. To change a fixed boundary, edit the source curves and rerun. There is no drawing-fit optimizer or guarantee of mathematical optimality.

## Detached historical figures and section guidance

Trace the detached figure's boundary curves and add them as an additional guide group. Choose **Section**, **DevelopedFace**, **OtherView**, or **Unknown**, as appropriate; Plan and Elevation are also available. Then describe the cut location/orientation or relation to the arch. If it is not known, leave Unknown rather than inventing a mapping. Keep that guide flat and provide its own reference clicks and consistent scale.

DeepSeek receives the classification, relationship, and sampled guide curves. Each arch option must include a visible **Guide comparison** explaining how the inferred shape relates to the curved guide edge, and what remains uncertain. Classified guides do not override the approved front/rear boundaries. This is qualitative assessment, not a measured section-fit check: without the physical cutting plane or development mapping, the tool cannot confirm a geometric match. A developed face is not automatically a planar slice. If a guide demands a shape outside the bounded thickness/transition model, the explanation must disclose that limitation.

## General workflow and the original point-count failure

General mode still asks DeepSeek for 3–16 cross-sections perpendicular to X, but now accepts **3–32 vertices** per section. A valid rectangle needs only four corners. If section counts differ, the script adds midpoint vertices on existing edges until their counts match, preserving their original corners and outlines. This does not solve ambiguous seam correspondence; inspect resulting lofts.

The old error “Each section needs 8 to 32 vertices” concerned AI-generated cross-sections, not the number of traced input curves. NonUniformArch does not ask DeepSeek for section vertices at all. In General mode, invalid counts now identify the option, section, and actual count.

## Progress, corrections, selection, and revision

Progress is printed in Rhino's output panel and prompt: contacting DeepSeek → response received → interpretation checks → creating each option → three previews ready. Requests are synchronous and may block Rhino for up to three minutes per request.

Malformed responses, invalid parameters, or crossing inferred arch profiles offer **one correction request**, only with your confirmation that it is another paid request. Declining does not call DeepSeek again; there are no automatic retry loops. Connection/account failures are reported directly. All arch alternatives are checked locally before creating any document geometry.

Three valid solids appear colored and labeled side by side. Choose Option1, Option2, or Option3 to save only that object from the new batch, or **KeepAllThree** to save all three objects and labels at their preview positions. After KeepAllThree, choose a target from that batch or Finish; choosing a revision target does not remove the other two. Keep finishes, while Revise requests three new interpretations using the target as context.

The initial single-option selection moves to the plan reference location only when no previously saved AI comparisons are present. On later script runs, existing saved AI objects are located and the new batch is placed beside them; existing objects are never converted, moved, or deleted. Later revision batches are placed farther along the plan width direction, beside retained objects. Accepting a revision **adds a new version** and preserves every previously saved alternative and parent object, even in the single-option workflow. Labels identify batch, revision number (0 for the initial generation), and option. Saved objects also contain parent-object and active/comparison metadata. KeepAllThree is available for revision batches too.

DiscardAll or Escape at the choice prompt removes only the current unsaved previews and their labels. Escape after KeepAllThree keeps that saved batch. Cancellation or failed generation never removes previously saved alternatives, parent versions, or approved interpreted curves. Original traced curves are never deleted. Failed construction removes unfinished previews and prints the failed option and explanation before showing “Modeling stopped.” Save the .3dm document normally; this revision session does not resume after restarting the script. Rhino Undo reverses the modeling session.

## Diagnosing section setup and old triangular objects

Curve-set identity is established before the outline review and checked immediately after approval. Section guides use the verified input layer; incomplete setup produces an explanatory error instead of a bare `curve_set` lookup. Curves and saved alternatives are preserved.

Each new NonUniformArch object reports and stores its surface count and must have exactly **six** surfaces. A solid with **2,336** surfaces matches the earlier triangular construction, not this updated path. Existing saved objects are intentionally not converted. Inspect only the newly generated object, verify the startup version and folder, and use Rhino **What** to check its surface count. Dense display lines alone are not proof of triangular faces.

## Verification and limitations

All 63 portable automated checks pass, covering polygon acceptance, corner-preserving count matching, invalid/crossing geometry, distinct arch options, sampled boundary preservation, unequal straight foot sides, closed-shell topology, small-tilt fitting, configurable limits, registration correction, preservation of originals, AI assessment/rejection, API errors, paid-correction consent, and retry limits. Mocked workflow checks cover adjustment review/approval, persistent interpreted curves, KeepAllThree, preservation of parent versions, revision placement, discarded revision batches, preview cleanup, and selection.

Rhino itself and your live DeepSeek key are not available in this environment. The earlier faceted prototype has generated objects inside Rhino, but the **new six-surface construction, joins, viewport display, and drawing agreement still require testing inside Rhino**. Automated surface-path checks use mocked Rhino calls; they are not evidence that actual Rhino lofting has succeeded. Rhino checks that created objects are valid closed solids; this does not certify global self-intersection freedom or engineering suitability. Inspect before fabrication.

This is a constrained single-arch/single-solid prototype, not a general historical drawing reconstruction engine. It does not infer labels from screenshots, support multi-stone assemblies, branching shapes, or arbitrary footprint geometry. Unknown guides inform DeepSeek's explanation and bounded choices; they do not override fixed arch boundaries.

## References

- RhinoScriptSyntax: https://developer.rhino3d.com/api/RhinoScriptSyntax
- RhinoCommon: https://developer.rhino3d.com/api/rhinocommon/
- DeepSeek API: https://api-docs.deepseek.com/
- DeepSeek JSON output: https://api-docs.deepseek.com/guides/json_mode
