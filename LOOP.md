# How to Start the Autonomous Loop

Copy and paste this prompt to an agent (Claude Code, Grok Build, Cursor, etc.):

---

Read `CLAUDE.md` and `SPEC.md` carefully.

Your job is to implement a working karaoke system that satisfies the updated Spec.

Key hard requirements:
- Use **yt-dlp** to download MVs
- Fetch lyrics from **Genius.com**
- Admin can choose which MV matches which lyrics
- Admin can overlay lyrics onto the MV
- Only **Completed** tracks (MV + lyrics matched) are shown to users
- Users can select and play completed tracks with lyric overlay

Process:
1. Review the current project state against the Spec.
2. Identify the biggest gap toward the Core Requirements.
3. Make the smallest possible change that closes part of that gap.
4. Verify the change.
5. Keep the change only if it improves correctness or completeness without violating Non-Goals or hard constraints.
6. Repeat until the Definition of Done is reached.

Do not replace yt-dlp.
Do not show incomplete tracks to users.
Do not implement Non-Goals.
When you believe the Core Requirements are met, stop and give a short status summary.

---

## Human Responsibilities
- Keep the Spec accurate
- Provide real YouTube URLs and song names for testing
- Review admin matching / overlay UX
- Confirm that only Completed tracks appear for users
