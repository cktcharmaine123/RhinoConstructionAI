# Project memory

## Product intent & audience

- Rhino 8 users who trace 2D drawings (plan, elevation, other guideline lines) into the Rhino viewport and want AI to interpret them into a cohesive 3D object.
- Workflow: trace lines from an existing drawing → input plan / elevation / additional guidelines → AI interprets → 3 selectable 3D options presented → user keeps one for revision or discards all.
- Users may not always understand what certain traced lines represent; those become optional guidance rather than strict constraints.

## Brand personality & voice

- Technical, precise, Rhino-automation tone.
- Caveats are stated plainly: results are approximate interpretations, not guaranteed optimal reconstructions or fabrication-ready geometry.

## Visual design & UX direction

- Rhino-native interaction: script run via Python 3 ScriptEditor.
- Selection UX: three preview solids offered; user chooses one to revise or discards all; original traced curves always preserved alongside previews.
- Single-solid interpretations per option (not multi-part assemblies at this stage).
- Both original input curves and AI-adjusted/interpreted curves kept in model space with distinct colors and labels; sets organized separately so either can be hidden.
- "Keep All Three" option: all three generated objects remain side-by-side; selecting one as revision target does not delete the other two.
- Revision flow: new revision previews generated beside retained objects; choosing a revision replaces only the revision target, not other saved alternatives; discarding revisions removes only new previews and keeps previously retained objects and curves.
- Existing single-option workflow retained for users who prefer less clutter.

## Decisions, constraints & rationale

- **No execution of AI-generated code** — AI interpretation is used to drive geometry creation, not to run arbitrary scripts.
- Files: `rhino_ai_modeler.py` (main script), `deepseek_bridge.py` (API layer), `README.md` (setup guidance). Bridge file lives beside main script.
- DeepSeek API key already held by the user.
- Aligned plan and elevation curves are expected as primary inputs; unclear lines treated as guidance.
- Prototype successfully generated three objects after curve adjustment — basic geometry creation verified inside Rhino.
- DeepSeek response validation is being checked/hardened.

## Open questions & assumptions

- When a revision is accepted, should the target's previous version also remain for comparison, or be replaced?
- How robust is curve alignment when plan and elevation are not perfectly registered?
- How does the tool handle scale / units mismatch between drawing and Rhino model?
- What revision mechanism is exposed after a user selects one of the three options?
- Does "other additional lines" need a classification UI, or is free-text guidance sufficient?
- Performance / latency of DeepSeek calls for complex curve sets is untested.
- Multi-solid or assembly output is out of scope for current prototype; future expansion unclear.