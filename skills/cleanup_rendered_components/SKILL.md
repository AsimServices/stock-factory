---
name: cleanup_rendered_components
description: >
  Removes Remotion source (image-lane TSX + Root.tsx registration, or payload
  folder + PayloadRoot.tsx registration) for jobs whose verified MP4 exists in
  remotion-video-creation/renders/<Account_N>/. Triggers when the user asks to
  clean or delete rendered components.
---

# Cleanup Rendered Components

## Source of truth

The ledger `pipeline/jobs.csv` plus the file `remotion-video-creation/renders/<Account_N>/<output_id>.mp4`.
A job is eligible only when its status is `rendered_verified` (or `metadata_done` if the user wants metadata first) AND that MP4 exists.

## Procedure

1. Run `uv run python factory.py cleanup-plan` (read-only). It prints DELETE/KEEP per job.
2. For each DELETE job, edit the files directly (no cleanup script):
   - image lane: delete `src/videos/<ComponentName>.tsx`; remove its import and `<Composition />` from `src/Root.tsx`.
   - payload lane: delete `src/payload/videos/<folder>/`; remove its import/alias/`<AliasNNN.Root />` from `src/payload/PayloadRoot.tsx`.
3. Run `npx tsc --noEmit` in `remotion-video-creation`.
4. Mark each cleaned job: `uv run python factory.py set <job_id> --status cleaned`.
5. Report what was removed and what was kept.

## Safety rules

- Never delete, move, rename, or modify any MP4 or anything inside `renders/`.
- Never delete source without an exact render match for that job's account.
- Never touch KEEP jobs or unrelated compositions.
- If no eligible jobs exist, stop with: `Nothing eligible for cleanup.`
