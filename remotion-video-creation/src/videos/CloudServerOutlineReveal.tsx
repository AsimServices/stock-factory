import React from "react";
import {
  AbsoluteFill,
  useCurrentFrame,
  useVideoConfig,
  interpolate,
  Easing,
} from "remotion";

// ============================================================================
// CloudServerOutlineReveal
// A clean 2D outline-construction animation of a cloud computing server icon.
// The server base draws first, then the cloud shape above, then connection
// lines and data-flow particles animate upward, finishing with a glow pulse.
//
// Resolution: 3840x2160 | FPS: 30 | Duration: 300 frames (10s)
// Style: Minimal tech vector outline, dark background, cyan-teal gradient
// ============================================================================

// -- Color palette --
const BG_COLOR = "#0a0a1a";
const STROKE_PRIMARY = "#00d4ff";
const STROKE_SECONDARY = "#00ffa3";
const ACCENT_BLUE = "#3b82f6";

// -- SVG helpers --
const clamp01 = (t: number) => Math.min(1, Math.max(0, t));

/**
 * Animates a path by revealing it progressively via stroke-dashoffset.
 */
const AnimatedPath: React.FC<{
  d: string;
  progress: number; // 0..1
  stroke?: string;
  strokeWidth?: number;
  opacity?: number;
  fill?: string;
}> = ({
  d,
  progress,
  stroke = STROKE_PRIMARY,
  strokeWidth = 6,
  opacity = 1,
  fill = "none",
}) => {
  // Use a large enough dasharray so the path is fully covered
  const totalLength = 4000;
  const dashOffset = totalLength * (1 - clamp01(progress));

  return (
    <path
      d={d}
      stroke={stroke}
      strokeWidth={strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      fill={fill}
      opacity={opacity}
      strokeDasharray={totalLength}
      strokeDashoffset={dashOffset}
      style={{ filter: `drop-shadow(0 0 6px ${stroke})` }}
    />
  );
};

/**
 * A single data-flow particle that travels upward along a connection line.
 */
const DataParticle: React.FC<{
  cx: number;
  startY: number;
  endY: number;
  progress: number; // 0..1  position along path
  opacity: number;
  radius?: number;
}> = ({ cx, startY, endY, progress, opacity, radius = 8 }) => {
  const y = interpolate(clamp01(progress), [0, 1], [startY, endY]);
  return (
    <circle
      cx={cx}
      cy={y}
      r={radius}
      fill={STROKE_SECONDARY}
      opacity={opacity * 0.9}
      style={{ filter: `drop-shadow(0 0 10px ${STROKE_SECONDARY})` }}
    />
  );
};

// ============================================================================
// Paths  (coordinates in a 800x600 viewBox, centered)
// ============================================================================

// Server base: a rounded rectangle with internal detail lines
const SERVER_BASE_OUTER =
  "M 250 420 L 250 370 Q 250 350 270 350 L 530 350 Q 550 350 550 370 L 550 420 Q 550 440 530 440 L 270 440 Q 250 440 250 420 Z";

// Server internal detail lines (drive bays, vents, status lights)
const SERVER_DETAIL_1 = "M 280 375 L 380 375"; // top bay line
const SERVER_DETAIL_2 = "M 280 395 L 380 395"; // bottom bay line
const SERVER_DETAIL_3 = "M 420 370 L 420 410"; // vertical divider
const SERVER_VENT_1 = "M 440 375 L 460 375";
const SERVER_VENT_2 = "M 470 375 L 490 375";
const SERVER_VENT_3 = "M 500 375 L 520 375";
const SERVER_VENT_4 = "M 440 395 L 460 395";
const SERVER_VENT_5 = "M 470 395 L 490 395";
const SERVER_VENT_6 = "M 500 395 L 520 395";
// Status indicator circles (small dots)
const SERVER_LED_1_CX = 295;
const SERVER_LED_1_CY = 415;
const SERVER_LED_2_CX = 315;
const SERVER_LED_2_CY = 415;

// Cloud shape above the server
const CLOUD_PATH =
  "M 310 260 Q 310 210 355 200 Q 370 170 400 170 Q 440 170 455 200 Q 500 195 510 230 Q 540 235 540 265 Q 540 300 505 305 L 310 305 Q 280 300 280 270 Q 280 255 310 260 Z";

// Cloud internal nodes (small circles representing compute nodes)
const CLOUD_NODE_POSITIONS = [
  { cx: 360, cy: 250 },
  { cx: 400, cy: 230 },
  { cx: 440, cy: 250 },
  { cx: 380, cy: 275 },
  { cx: 420, cy: 275 },
];

// Cloud internal connection lines between nodes
const CLOUD_INTERNAL_LINES = [
  "M 360 250 L 400 230",
  "M 400 230 L 440 250",
  "M 360 250 L 380 275",
  "M 440 250 L 420 275",
  "M 380 275 L 420 275",
  "M 400 230 L 400 260",
];

// Vertical connection lines (server to cloud)
const CONNECTION_LINE_1 = "M 370 350 L 370 305";
const CONNECTION_LINE_2 = "M 400 350 L 400 305";
const CONNECTION_LINE_3 = "M 430 350 L 430 305";

// Particle lanes
const PARTICLE_LANES = [
  { cx: 370, startY: 348, endY: 307 },
  { cx: 400, startY: 348, endY: 307 },
  { cx: 430, startY: 348, endY: 307 },
];

// ============================================================================
// Main component
// ============================================================================

export const CloudServerOutlineReveal: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  // ---- Scene 1: Server Base (frames 0 - 90) ----
  const serverOutlineProgress = interpolate(frame, [0, 75], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });

  const serverDetailsProgress = interpolate(frame, [50, 90], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.quad),
  });

  const serverLedOpacity = interpolate(frame, [70, 90], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  // ---- Scene 2: Cloud shape (frames 60 - 180) ----
  const cloudProgress = interpolate(frame, [60, 160], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });

  const cloudNodesOpacity = interpolate(frame, [130, 175], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  const cloudInternalProgress = interpolate(frame, [145, 185], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.quad),
  });

  // ---- Scene 3: Connection lines & particles (frames 140 - 240) ----
  const connectionProgress = interpolate(frame, [140, 190], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });

  // Particles loop continuously once they start
  const particlesActive = frame >= 180;
  const particleCycleFrames = 30;

  // ---- Scene 4: Glow & hold (frames 200 - 300) ----
  const glowOpacity = interpolate(frame, [200, 240], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  // Breathing / pulse effect
  const breathe =
    frame >= 220
      ? interpolate(
          Math.sin(((frame - 220) / fps) * Math.PI * 1.2),
          [-1, 1],
          [0.75, 1]
        )
      : 1;

  // Overall scene fade-in from black
  const sceneFadeIn = interpolate(frame, [0, 15], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <AbsoluteFill
      style={{
        backgroundColor: BG_COLOR,
        justifyContent: "center",
        alignItems: "center",
        opacity: sceneFadeIn,
      }}
    >
      <svg
        viewBox="0 0 800 600"
        width="100%"
        height="100%"
        xmlns="http://www.w3.org/2000/svg"
        style={{ maxWidth: 3200, maxHeight: 1800 }}
      >
        <defs>
          {/* Gradient for primary strokes */}
          <linearGradient
            id="strokeGrad"
            x1="0%"
            y1="0%"
            x2="100%"
            y2="100%"
          >
            <stop offset="0%" stopColor={STROKE_PRIMARY} />
            <stop offset="100%" stopColor={STROKE_SECONDARY} />
          </linearGradient>

          {/* Glow filter */}
          <filter id="glow" x="-50%" y="-50%" width="200%" height="200%">
            <feGaussianBlur stdDeviation="8" result="blur" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>

          {/* Subtle outer glow for the full icon */}
          <filter
            id="outerGlow"
            x="-100%"
            y="-100%"
            width="300%"
            height="300%"
          >
            <feGaussianBlur stdDeviation="18" result="blur" />
            <feFlood floodColor={STROKE_PRIMARY} floodOpacity="0.3" />
            <feComposite in2="blur" operator="in" />
            <feMerge>
              <feMergeNode />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>

        {/* ============================================ */}
        {/* Background grid (subtle tech aesthetic)     */}
        {/* ============================================ */}
        <g opacity={0.06 * breathe}>
          {Array.from({ length: 20 }).map((_, i) => (
            <line
              key={`vg-${i}`}
              x1={40 * (i + 1)}
              y1={0}
              x2={40 * (i + 1)}
              y2={600}
              stroke={STROKE_PRIMARY}
              strokeWidth={0.5}
            />
          ))}
          {Array.from({ length: 15 }).map((_, i) => (
            <line
              key={`hg-${i}`}
              x1={0}
              y1={40 * (i + 1)}
              x2={800}
              y2={40 * (i + 1)}
              stroke={STROKE_PRIMARY}
              strokeWidth={0.5}
            />
          ))}
        </g>

        {/* ============================================ */}
        {/* Scene 1: Server Base                         */}
        {/* ============================================ */}
        <g opacity={breathe}>
          {/* Server outer shell */}
          <AnimatedPath
            d={SERVER_BASE_OUTER}
            progress={serverOutlineProgress}
            stroke="url(#strokeGrad)"
            strokeWidth={5}
          />

          {/* Server detail lines */}
          {[
            SERVER_DETAIL_1,
            SERVER_DETAIL_2,
            SERVER_DETAIL_3,
            SERVER_VENT_1,
            SERVER_VENT_2,
            SERVER_VENT_3,
            SERVER_VENT_4,
            SERVER_VENT_5,
            SERVER_VENT_6,
          ].map((d, i) => (
            <AnimatedPath
              key={`sd-${i}`}
              d={d}
              progress={serverDetailsProgress}
              stroke={STROKE_PRIMARY}
              strokeWidth={2.5}
              opacity={serverDetailsProgress}
            />
          ))}

          {/* LED indicators */}
          <circle
            cx={SERVER_LED_1_CX}
            cy={SERVER_LED_1_CY}
            r={4}
            fill={STROKE_SECONDARY}
            opacity={serverLedOpacity}
            style={{
              filter: `drop-shadow(0 0 6px ${STROKE_SECONDARY})`,
            }}
          />
          <circle
            cx={SERVER_LED_2_CX}
            cy={SERVER_LED_2_CY}
            r={4}
            fill={ACCENT_BLUE}
            opacity={serverLedOpacity}
            style={{
              filter: `drop-shadow(0 0 6px ${ACCENT_BLUE})`,
            }}
          />
        </g>

        {/* ============================================ */}
        {/* Scene 2: Cloud Shape                         */}
        {/* ============================================ */}
        <g opacity={breathe}>
          <AnimatedPath
            d={CLOUD_PATH}
            progress={cloudProgress}
            stroke="url(#strokeGrad)"
            strokeWidth={5}
          />

          {/* Cloud internal network lines */}
          {CLOUD_INTERNAL_LINES.map((d, i) => (
            <AnimatedPath
              key={`cl-${i}`}
              d={d}
              progress={cloudInternalProgress}
              stroke={ACCENT_BLUE}
              strokeWidth={1.8}
              opacity={cloudInternalProgress * 0.7}
            />
          ))}

          {/* Cloud compute nodes */}
          {CLOUD_NODE_POSITIONS.map((pos, i) => (
            <circle
              key={`cn-${i}`}
              cx={pos.cx}
              cy={pos.cy}
              r={5}
              fill={STROKE_PRIMARY}
              opacity={cloudNodesOpacity * 0.85}
              style={{
                filter: `drop-shadow(0 0 4px ${STROKE_PRIMARY})`,
              }}
            />
          ))}
        </g>

        {/* ============================================ */}
        {/* Scene 3: Connection Lines & Data Particles   */}
        {/* ============================================ */}
        <g opacity={breathe}>
          {[CONNECTION_LINE_1, CONNECTION_LINE_2, CONNECTION_LINE_3].map(
            (d, i) => (
              <AnimatedPath
                key={`conn-${i}`}
                d={d}
                progress={connectionProgress}
                stroke={ACCENT_BLUE}
                strokeWidth={2}
                opacity={connectionProgress * 0.6}
              />
            )
          )}

          {/* Data flow particles */}
          {particlesActive &&
            PARTICLE_LANES.map((lane, laneIdx) => {
              // Stagger each lane
              const offset = laneIdx * (particleCycleFrames / 3);
              const cyclePos =
                ((frame - 180 + offset) % particleCycleFrames) /
                particleCycleFrames;
              const pOpacity = interpolate(
                cyclePos,
                [0, 0.2, 0.8, 1],
                [0, 1, 1, 0]
              );
              return (
                <DataParticle
                  key={`dp-${laneIdx}`}
                  cx={lane.cx}
                  startY={lane.startY}
                  endY={lane.endY}
                  progress={cyclePos}
                  opacity={pOpacity}
                  radius={5}
                />
              );
            })}
        </g>

        {/* ============================================ */}
        {/* Scene 4: Overall glow pulse                  */}
        {/* ============================================ */}
        {glowOpacity > 0 && (
          <g opacity={glowOpacity * 0.35 * breathe}>
            {/* Re-draw key shapes as glow underlays */}
            <path
              d={SERVER_BASE_OUTER}
              stroke={STROKE_PRIMARY}
              strokeWidth={12}
              fill="none"
              filter="url(#outerGlow)"
              opacity={0.4}
            />
            <path
              d={CLOUD_PATH}
              stroke={STROKE_PRIMARY}
              strokeWidth={12}
              fill="none"
              filter="url(#outerGlow)"
              opacity={0.4}
            />
          </g>
        )}
      </svg>
    </AbsoluteFill>
  );
};

export default CloudServerOutlineReveal;
