import React from "react";
import {
  AbsoluteFill,
  useCurrentFrame,
  useVideoConfig,
  interpolate,
  Easing,
} from "remotion";

// ============================================================================
// MicrochipProcessorOutlineReveal
// A clean 2D outline-construction animation of a microchip / CPU processor.
// The chip body draws first, then pins extend from all four sides, then
// internal die circuitry traces reveal, finishing with signal pulses and glow.
//
// Resolution: 3840x2160 | FPS: 30 | Duration: 300 frames (10s)
// Style: Minimal tech vector outline, dark background, cyan-teal gradient
// ============================================================================

// -- Color palette --
const BG_COLOR = "#0a0a1a";
const STROKE_PRIMARY = "#00d4ff";
const STROKE_SECONDARY = "#00ffa3";
const ACCENT_BLUE = "#3b82f6";

// -- Helpers --
const clamp01 = (t: number) => Math.min(1, Math.max(0, t));

/**
 * Animates a path by revealing it progressively via stroke-dashoffset.
 */
const AnimatedPath: React.FC<{
  d: string;
  progress: number;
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
 * A signal pulse that travels along a pin line.
 */
const SignalPulse: React.FC<{
  x: number;
  startY: number;
  endY: number;
  progress: number;
  opacity: number;
  horizontal?: boolean;
  startX?: number;
  endX?: number;
}> = ({
  x,
  startY,
  endY,
  progress,
  opacity,
  horizontal = false,
  startX = 0,
  endX = 0,
}) => {
  if (horizontal) {
    const cx = interpolate(clamp01(progress), [0, 1], [startX, endX]);
    return (
      <circle
        cx={cx}
        cy={startY}
        r={5}
        fill={STROKE_SECONDARY}
        opacity={opacity * 0.9}
        style={{ filter: `drop-shadow(0 0 8px ${STROKE_SECONDARY})` }}
      />
    );
  }
  const cy = interpolate(clamp01(progress), [0, 1], [startY, endY]);
  return (
    <circle
      cx={x}
      cy={cy}
      r={5}
      fill={STROKE_SECONDARY}
      opacity={opacity * 0.9}
      style={{ filter: `drop-shadow(0 0 8px ${STROKE_SECONDARY})` }}
    />
  );
};

// ============================================================================
// SVG Paths (viewBox 0 0 800 600, centered)
// ============================================================================

// Chip body: rounded rectangle centered at (400, 300), size ~220x220
const CHIP_BODY =
  "M 310 190 Q 290 190 290 210 L 290 390 Q 290 410 310 410 L 490 410 Q 510 410 510 390 L 510 210 Q 510 190 490 190 Z";

// Pin-1 orientation notch (small arc in top-left corner)
const PIN1_NOTCH = "M 310 190 Q 320 200 310 210";

// Inner die area
const INNER_DIE =
  "M 340 230 L 460 230 L 460 370 L 340 370 Z";

// -- Pins: 7 per side --
// Top pins (extending upward from chip body)
const TOP_PINS = [
  "M 330 190 L 330 155",
  "M 356 190 L 356 155",
  "M 382 190 L 382 155",
  "M 400 190 L 400 145",
  "M 418 190 L 418 155",
  "M 444 190 L 444 155",
  "M 470 190 L 470 155",
];

// Bottom pins (extending downward)
const BOTTOM_PINS = [
  "M 330 410 L 330 445",
  "M 356 410 L 356 445",
  "M 382 410 L 382 445",
  "M 400 410 L 400 455",
  "M 418 410 L 418 445",
  "M 444 410 L 444 445",
  "M 470 410 L 470 445",
];

// Left pins (extending leftward)
const LEFT_PINS = [
  "M 290 230 L 255 230",
  "M 290 256 L 255 256",
  "M 290 282 L 255 282",
  "M 290 300 L 245 300",
  "M 290 318 L 255 318",
  "M 290 344 L 255 344",
  "M 290 370 L 255 370",
];

// Right pins (extending rightward)
const RIGHT_PINS = [
  "M 510 230 L 545 230",
  "M 510 256 L 545 256",
  "M 510 282 L 545 282",
  "M 510 300 L 555 300",
  "M 510 318 L 545 318",
  "M 510 344 L 545 344",
  "M 510 370 L 545 370",
];

// Pin tip caps (small horizontal/vertical bars at pin ends)
const TOP_PIN_CAPS = [
  "M 324 155 L 336 155",
  "M 350 155 L 362 155",
  "M 376 155 L 388 155",
  "M 394 145 L 406 145",
  "M 412 155 L 424 155",
  "M 438 155 L 450 155",
  "M 464 155 L 476 155",
];

const BOTTOM_PIN_CAPS = [
  "M 324 445 L 336 445",
  "M 350 445 L 362 445",
  "M 376 445 L 388 445",
  "M 394 455 L 406 455",
  "M 412 445 L 424 445",
  "M 438 445 L 450 445",
  "M 464 445 L 476 445",
];

const LEFT_PIN_CAPS = [
  "M 255 224 L 255 236",
  "M 255 250 L 255 262",
  "M 255 276 L 255 288",
  "M 245 294 L 245 306",
  "M 255 312 L 255 324",
  "M 255 338 L 255 350",
  "M 255 364 L 255 376",
];

const RIGHT_PIN_CAPS = [
  "M 545 224 L 545 236",
  "M 545 250 L 545 262",
  "M 545 276 L 545 288",
  "M 555 294 L 555 306",
  "M 545 312 L 545 324",
  "M 545 338 L 545 350",
  "M 545 364 L 545 376",
];

// Internal die circuit traces
const CIRCUIT_TRACES = [
  // Horizontal traces
  "M 350 260 L 420 260",
  "M 360 290 L 450 290",
  "M 350 320 L 430 320",
  "M 370 350 L 450 350",
  // Vertical traces
  "M 370 240 L 370 280",
  "M 400 250 L 400 310",
  "M 430 270 L 430 360",
  // Diagonal junction connectors
  "M 370 280 L 390 290",
  "M 430 290 L 450 270",
  "M 400 310 L 420 320",
];

// Internal die node positions (junction points)
const DIE_NODES = [
  { cx: 370, cy: 260 },
  { cx: 420, cy: 260 },
  { cx: 400, cy: 290 },
  { cx: 370, cy: 320 },
  { cx: 430, cy: 320 },
  { cx: 400, cy: 350 },
  { cx: 450, cy: 290 },
  { cx: 430, cy: 350 },
];

// Signal pulse lanes (along center pins, inward)
const SIGNAL_LANES_TOP = [
  { x: 400, startY: 145, endY: 230 },
];
const SIGNAL_LANES_BOTTOM = [
  { x: 400, startY: 455, endY: 370 },
];
const SIGNAL_LANES_LEFT = [
  { y: 300, startX: 245, endX: 340 },
];
const SIGNAL_LANES_RIGHT = [
  { y: 300, startX: 555, endX: 460 },
];

// ============================================================================
// Main component
// ============================================================================

export const MicrochipProcessorOutlineReveal: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  // ---- Scene 1: Chip body (frames 0–90) ----
  const chipBodyProgress = interpolate(frame, [0, 80], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });

  const notchProgress = interpolate(frame, [60, 85], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.quad),
  });

  // ---- Scene 2: Pins extend (frames 60–160) ----
  const pinsProgress = interpolate(frame, [60, 140], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });

  const pinCapsOpacity = interpolate(frame, [120, 155], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  // ---- Scene 3: Inner die + circuits (frames 130–220) ----
  const innerDieProgress = interpolate(frame, [130, 170], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.cubic),
  });

  const circuitProgress = interpolate(frame, [155, 210], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.quad),
  });

  const nodesOpacity = interpolate(frame, [180, 215], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  // ---- Scene 4: Signals + glow (frames 190–300) ----
  const signalsActive = frame >= 200;
  const signalCycleFrames = 36;

  const glowOpacity = interpolate(frame, [220, 260], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  const breathe =
    frame >= 240
      ? interpolate(
          Math.sin(((frame - 240) / fps) * Math.PI * 1.2),
          [-1, 1],
          [0.75, 1]
        )
      : 1;

  // Overall scene fade-in
  const sceneFadeIn = interpolate(frame, [0, 15], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  // Staggered pin progress per-pin
  const pinStagger = (index: number, total: number) => {
    const staggerDelay = 0.08;
    const adjustedProgress = clamp01(
      (pinsProgress - index * staggerDelay) / (1 - (total - 1) * staggerDelay)
    );
    return adjustedProgress;
  };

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
          <linearGradient
            id="chipStrokeGrad"
            x1="0%"
            y1="0%"
            x2="100%"
            y2="100%"
          >
            <stop offset="0%" stopColor={STROKE_PRIMARY} />
            <stop offset="100%" stopColor={STROKE_SECONDARY} />
          </linearGradient>

          <filter id="chipGlow" x="-50%" y="-50%" width="200%" height="200%">
            <feGaussianBlur stdDeviation="8" result="blur" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>

          <filter
            id="chipOuterGlow"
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
        {/* Background grid                              */}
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
        {/* Scene 1: Chip Body                           */}
        {/* ============================================ */}
        <g opacity={breathe}>
          <AnimatedPath
            d={CHIP_BODY}
            progress={chipBodyProgress}
            stroke="url(#chipStrokeGrad)"
            strokeWidth={5}
          />

          {/* Pin-1 notch */}
          <AnimatedPath
            d={PIN1_NOTCH}
            progress={notchProgress}
            stroke={STROKE_SECONDARY}
            strokeWidth={3}
            opacity={notchProgress}
          />
        </g>

        {/* ============================================ */}
        {/* Scene 2: Pins                                */}
        {/* ============================================ */}
        <g opacity={breathe}>
          {/* Top pins */}
          {TOP_PINS.map((d, i) => (
            <AnimatedPath
              key={`tp-${i}`}
              d={d}
              progress={pinStagger(i, TOP_PINS.length)}
              stroke={STROKE_PRIMARY}
              strokeWidth={3}
              opacity={pinsProgress}
            />
          ))}
          {TOP_PIN_CAPS.map((d, i) => (
            <AnimatedPath
              key={`tpc-${i}`}
              d={d}
              progress={pinCapsOpacity}
              stroke={STROKE_PRIMARY}
              strokeWidth={2.5}
              opacity={pinCapsOpacity}
            />
          ))}

          {/* Bottom pins */}
          {BOTTOM_PINS.map((d, i) => (
            <AnimatedPath
              key={`bp-${i}`}
              d={d}
              progress={pinStagger(i, BOTTOM_PINS.length)}
              stroke={STROKE_PRIMARY}
              strokeWidth={3}
              opacity={pinsProgress}
            />
          ))}
          {BOTTOM_PIN_CAPS.map((d, i) => (
            <AnimatedPath
              key={`bpc-${i}`}
              d={d}
              progress={pinCapsOpacity}
              stroke={STROKE_PRIMARY}
              strokeWidth={2.5}
              opacity={pinCapsOpacity}
            />
          ))}

          {/* Left pins */}
          {LEFT_PINS.map((d, i) => (
            <AnimatedPath
              key={`lp-${i}`}
              d={d}
              progress={pinStagger(i, LEFT_PINS.length)}
              stroke={STROKE_PRIMARY}
              strokeWidth={3}
              opacity={pinsProgress}
            />
          ))}
          {LEFT_PIN_CAPS.map((d, i) => (
            <AnimatedPath
              key={`lpc-${i}`}
              d={d}
              progress={pinCapsOpacity}
              stroke={STROKE_PRIMARY}
              strokeWidth={2.5}
              opacity={pinCapsOpacity}
            />
          ))}

          {/* Right pins */}
          {RIGHT_PINS.map((d, i) => (
            <AnimatedPath
              key={`rp-${i}`}
              d={d}
              progress={pinStagger(i, RIGHT_PINS.length)}
              stroke={STROKE_PRIMARY}
              strokeWidth={3}
              opacity={pinsProgress}
            />
          ))}
          {RIGHT_PIN_CAPS.map((d, i) => (
            <AnimatedPath
              key={`rpc-${i}`}
              d={d}
              progress={pinCapsOpacity}
              stroke={STROKE_PRIMARY}
              strokeWidth={2.5}
              opacity={pinCapsOpacity}
            />
          ))}
        </g>

        {/* ============================================ */}
        {/* Scene 3: Inner Die + Circuit Traces          */}
        {/* ============================================ */}
        <g opacity={breathe}>
          {/* Inner die outline */}
          <AnimatedPath
            d={INNER_DIE}
            progress={innerDieProgress}
            stroke={ACCENT_BLUE}
            strokeWidth={2.5}
            opacity={innerDieProgress * 0.8}
          />

          {/* Circuit traces */}
          {CIRCUIT_TRACES.map((d, i) => (
            <AnimatedPath
              key={`ct-${i}`}
              d={d}
              progress={circuitProgress}
              stroke={ACCENT_BLUE}
              strokeWidth={1.8}
              opacity={circuitProgress * 0.7}
            />
          ))}

          {/* Junction nodes */}
          {DIE_NODES.map((pos, i) => (
            <circle
              key={`dn-${i}`}
              cx={pos.cx}
              cy={pos.cy}
              r={4}
              fill={STROKE_PRIMARY}
              opacity={nodesOpacity * 0.85}
              style={{
                filter: `drop-shadow(0 0 4px ${STROKE_PRIMARY})`,
              }}
            />
          ))}
        </g>

        {/* ============================================ */}
        {/* Scene 4: Signal Pulses                       */}
        {/* ============================================ */}
        {signalsActive && (
          <g opacity={breathe}>
            {/* Top center signal */}
            {SIGNAL_LANES_TOP.map((lane, idx) => {
              const offset = idx * (signalCycleFrames / 2);
              const cyclePos =
                ((frame - 200 + offset) % signalCycleFrames) /
                signalCycleFrames;
              const pOpacity = interpolate(
                cyclePos,
                [0, 0.15, 0.85, 1],
                [0, 1, 1, 0]
              );
              return (
                <SignalPulse
                  key={`st-${idx}`}
                  x={lane.x}
                  startY={lane.startY}
                  endY={lane.endY}
                  progress={cyclePos}
                  opacity={pOpacity}
                />
              );
            })}

            {/* Bottom center signal */}
            {SIGNAL_LANES_BOTTOM.map((lane, idx) => {
              const offset = idx * (signalCycleFrames / 2) + 9;
              const cyclePos =
                ((frame - 200 + offset) % signalCycleFrames) /
                signalCycleFrames;
              const pOpacity = interpolate(
                cyclePos,
                [0, 0.15, 0.85, 1],
                [0, 1, 1, 0]
              );
              return (
                <SignalPulse
                  key={`sb-${idx}`}
                  x={lane.x}
                  startY={lane.startY}
                  endY={lane.endY}
                  progress={cyclePos}
                  opacity={pOpacity}
                />
              );
            })}

            {/* Left center signal */}
            {SIGNAL_LANES_LEFT.map((lane, idx) => {
              const offset = idx * (signalCycleFrames / 2) + 18;
              const cyclePos =
                ((frame - 200 + offset) % signalCycleFrames) /
                signalCycleFrames;
              const pOpacity = interpolate(
                cyclePos,
                [0, 0.15, 0.85, 1],
                [0, 1, 1, 0]
              );
              return (
                <SignalPulse
                  key={`sl-${idx}`}
                  x={0}
                  startY={lane.y}
                  endY={lane.y}
                  progress={cyclePos}
                  opacity={pOpacity}
                  horizontal
                  startX={lane.startX}
                  endX={lane.endX}
                />
              );
            })}

            {/* Right center signal */}
            {SIGNAL_LANES_RIGHT.map((lane, idx) => {
              const offset = idx * (signalCycleFrames / 2) + 27;
              const cyclePos =
                ((frame - 200 + offset) % signalCycleFrames) /
                signalCycleFrames;
              const pOpacity = interpolate(
                cyclePos,
                [0, 0.15, 0.85, 1],
                [0, 1, 1, 0]
              );
              return (
                <SignalPulse
                  key={`sr-${idx}`}
                  x={0}
                  startY={lane.y}
                  endY={lane.y}
                  progress={cyclePos}
                  opacity={pOpacity}
                  horizontal
                  startX={lane.startX}
                  endX={lane.endX}
                />
              );
            })}
          </g>
        )}

        {/* ============================================ */}
        {/* Scene 4: Overall glow pulse                  */}
        {/* ============================================ */}
        {glowOpacity > 0 && (
          <g opacity={glowOpacity * 0.35 * breathe}>
            <path
              d={CHIP_BODY}
              stroke={STROKE_PRIMARY}
              strokeWidth={12}
              fill="none"
              filter="url(#chipOuterGlow)"
              opacity={0.4}
            />
            <path
              d={INNER_DIE}
              stroke={ACCENT_BLUE}
              strokeWidth={8}
              fill="none"
              filter="url(#chipOuterGlow)"
              opacity={0.3}
            />
          </g>
        )}
      </svg>
    </AbsoluteFill>
  );
};

export default MicrochipProcessorOutlineReveal;
