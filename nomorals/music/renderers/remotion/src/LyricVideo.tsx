import React from "react";
import {
  AbsoluteFill,
  interpolate,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

export type LyricLine = { start: number; end: number; text: string };

export type LyricVideoProps = {
  title: string;
  artist: string;
  lines: LyricLine[];
  bg: string;
  accent: string;
  active: string;
};

// The sample song — original words written for the test, 6 seconds.
// The pipeline replaces these props with the real song's lines.
export const lyricVideoProps: LyricVideoProps = {
  title: "Morning Light",
  artist: "Test Song",
  lines: [
    { start: 0, end: 2, text: "Hello world sing along" },
    { start: 2, end: 4, text: "Voices rise into the night" },
    { start: 4, end: 6, text: "We keep the light alive" },
  ],
  bg: "#0b0014",
  accent: "#ff2e88",
  active: "#ffd60a",
};

export const LyricVideo: React.FC<LyricVideoProps> = ({
  title,
  artist,
  lines,
  bg,
  accent,
  active,
}) => {
  const frame = useCurrentFrame();
  const { fps, height } = useVideoConfig();
  const t = frame / fps;
  const line = lines.find((l) => t >= l.start && t < l.end);
  // 5-frame fade-in on each line; the outgoing line simply leaves.
  const opacity = line
    ? interpolate(frame, [line.start * fps, line.start * fps + 5], [0, 1], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
      })
    : 0;
  return (
    <AbsoluteFill
      style={{
        background: `linear-gradient(180deg, ${bg} 0%, ${accent} 100%)`,
        fontFamily: "sans-serif",
      }}
    >
      <div
        style={{
          position: "absolute",
          top: height * 0.12,
          width: "100%",
          textAlign: "center",
          color: active,
          fontSize: Math.max(20, height * 0.03),
          fontWeight: 700,
        }}
      >
        {title}
        {artist ? ` — ${artist}` : ""}
      </div>
      {line && (
        <div
          style={{
            position: "absolute",
            top: height * 0.5,
            width: "100%",
            textAlign: "center",
            color: "#ffffff",
            fontSize: Math.max(28, height * 0.045),
            fontWeight: 700,
            textShadow: "0 2px 0 #000",
            opacity,
          }}
        >
          {line.text}
        </div>
      )}
    </AbsoluteFill>
  );
};
