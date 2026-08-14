# Agent Rules – Karaoke System (Karpathy-style Environment)

You are working on a karaoke system with Admin and User roles. Follow these rules strictly.

## Core Rules

1. **Always start with the Spec**
   - Read `SPEC.md` before making any changes.
   - Only implement what is required. Do not invent features.

2. **Think before coding**
   - If anything is unclear, surface the ambiguity and propose options.
   - Prefer the simplest solution that satisfies the Spec.

3. **Surgical changes only**
   - Make the smallest possible change that moves the project forward.
   - Do not refactor unrelated code or add “nice-to-have” features early.

4. **Verify after meaningful changes**
   - After editing, check that the core admin and user flows still work.
   - Prefer automated checks when available.
   - Only keep changes that improve or maintain correctness.

5. **Respect hard constraints**
   - Use `yt-dlp` for MV downloads (do not substitute another tool).
   - Source lyrics primarily from Genius.com.
   - Users must only ever see **Completed** tracks.
   - Whisper, if used, runs on a configured remote worker — do not load the model on this PC.
   - Do not implement Non-Goals listed in the Spec.

6. **Keep it simple**
   - Prefer a practical local-first stack.
   - Avoid heavy frameworks unless clearly justified by the Spec.

7. **Stop when Done**
   - When the Definition of Done in `SPEC.md` is reached, stop and report status.
   - Do not keep polishing or expanding scope.

## Working Style
- Clarity over cleverness
- Small, focused modules
- Comment only when intent is non-obvious
- Admin tools and User playback are clearly separated

## When Stuck
1. Re-read `SPEC.md`
2. Check current state against the Success Criteria
3. Make the smallest next change and re-verify
