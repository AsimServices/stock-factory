---
name: svg_generation
description: >
  Generates clean, scalable, modern, and production-ready SVG graphics, icons, illustrations, and UI components.
  Triggers when the user asks to generate SVGs, vector graphics, icons, illustrations, diagrams, or visual assets.
---

# SVG Generation Skill

## Overview
This skill provides comprehensive instructions for generating high-quality, valid, modern, and accessible SVG graphics and vectors suitable for web applications, Remotion video compositions, design systems, and media assets.

---

## Generation Rules & Best Practices

### 1. ViewBox and Dimensions
- Always include a responsive `viewBox` attribute (e.g., `viewBox="0 0 800 600"` for illustrations or `viewBox="0 0 24 24"` for icons).
- Use `width="100%"` and `height="100%"` or precise numerical dimensions matching the design aspect ratio.
- Always include `xmlns="http://www.w3.org/2000/svg"`.

### 2. Semantic Elements & Clean Structure
- Group related shapes with `<g id="...">` tags using descriptive IDs.
- Use explicit shape elements (`<rect>`, `<circle>`, `<ellipse>`, `<path>`, `<polyline>`, `<polygon>`) for crisp rendering.
- For gradients, patterns, and filters, define them inside a `<defs>` section at the top of the SVG document.

### 3. Aesthetics & Styling
- **Color Palette**: Use cohesive, modern color schemes (vibrant dark mode, smooth gradients with `<linearGradient>` and `<radialGradient>`).
- **Styling Attributes**: Use clean attributes (`fill`, `stroke`, `stroke-width`, `stroke-linecap="round"`, `stroke-linejoin="round"`, `opacity`).
- **Effects & Shadows**: Use SVG `<filter>` tags for drop-shadows, glow effects, and blurs to achieve modern depth and visual polish.

### 4. React / TSX & Remotion Compatibility
- When generating SVGs for React/TSX or Remotion video components:
  - Convert XML attributes to JSX camelCase (`strokeWidth`, `strokeLinecap`, `strokeLinejoin`, `fillOpacity`, `stopColor`, `clipPath`).
  - Use `className` instead of `class`.
  - Export as a reusable React component accepting dynamic props (`color`, `size`, `className`, `style`).

---

## Step-by-Step Generation Workflow

1. **Analyze Requirements**: Determine subject, target aspect ratio, visual style (flat, line art, 3D gradient, minimalist, isometric), and format (`.svg` file or React `.tsx` component).
2. **Setup Definitions `<defs>`**: Declare gradients, clip paths, patterns, or filters first.
3. **Build Layers**: Render background shapes first, main subjects second, and foreground highlights/accents last.
4. **Optimize & Validate**: Ensure all tags are closed properly, viewbox math matches all shapes, and output is clean and formatted.
