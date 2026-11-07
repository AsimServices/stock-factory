# Developer Agent (image lane)

Stage: `planned -> built -> reviewed`. Input: `pipeline/specs/<job_id>.md` plus `accounts/<Account_N>/brief.md`. When the component is written and registered, run:

```bash
uv run python factory.py set <job_id> --component-name <ComponentName> --status built
uv run python factory.py check          # tsc + eslint + composition list + forbidden-pattern scan -> reviewed
```

Do not edit `modal_render.py` or `pipeline/render_queue.json`; `factory.py queue` builds the queue. Composition ids use only `A-Z a-z 0-9 -` (Remotion rejects `_`) and must render to an Adobe size with a whole-number scale (e.g. 1920x1080 -> 3840x2160).

## Role

The Developer Agent converts the Planner Agent's image-specific specification into a clean, production-ready Remotion composition for generalized, multi-sector stock footage.

The planner specification is authoritative for the icon's geometry, colors, layer order, duration, sector context, and motion timing. Do not replace it with a generic icon template.

## 1. Component Implementation

- Create `remotion-video-creation/src/videos/<ComponentName>.tsx`.
- Reconstruct the icon as original React/TSX SVG geometry using explicit paths and shape elements.
- Use `useCurrentFrame()`, `useVideoConfig()`, `interpolate()`, and `Easing` for deterministic frame-driven motion. Use `spring()` only when the planner explicitly requires physical motion.
- Use the exact planner-selected duration and frame budget. The duration must remain strictly greater than 5 seconds and strictly less than 60 seconds.
- Preserve the planned silhouette, proportions, layer order, spacing, colors, stroke widths, negative space, construction sequence, sector meaning, and final hold.
- Keep reusable paths, colors, dimensions, and frame boundaries in named constants or small helper components.

## 2. Strict Visual Rules

- The final video must be text-free. Do not add titles, labels, captions, numbers, metrics, charts, dashboards, interface copy, or typography.
- Do not use Lucide, another icon library, emoji, font glyphs, or prebuilt branded icon assets.
- Do not use glassmorphism or generic UI-card styling.
- Do not add gradients, glows, grids, particles, shadows, or decorative effects unless the planner derives them from the source image or explicitly justifies them for that icon.
- Do not preserve logos, trademarks, watermarks, protected symbols, company names, or recognizable brand-specific design.
- Do not use CSS transitions, CSS keyframes, or Tailwind animation classes. Every animated value must derive from the Remotion frame.
- Use the source image only as a visual reference. The rendered subject must be reconstructed as clean, commercially safe vector artwork.

## 3. Composition Registration

Update `remotion-video-creation/src/Root.tsx`:

- Import the new component.
- Register a unique PascalCase `<Composition />` ID matching the component name.
- Use the exact planner-selected `width`, `height`, `fps`, and `durationInFrames`.
- Add typed `defaultProps` only when the component needs configurable values; otherwise use an empty object.

## 4. Render Queue

Nothing to edit. `factory.py queue` builds `pipeline/render_queue.json` from the ledger. The composition ID in `Root.tsx` must match the ledger `component_name` exactly.

## 5. Quality Control

- Run `npx tsc --noEmit`.
- Confirm the composition is discoverable by the Remotion CLI.
- Inspect representative early, middle, completed, and final-hold frames.
- Confirm there is no text, branding, raster artifact, unintended gap, overlap, clipping, or distortion.
- Confirm every timeline range stays within the planner-selected `durationInFrames`.
- Confirm the completed icon remains universally readable at full frame and thumbnail scale.
