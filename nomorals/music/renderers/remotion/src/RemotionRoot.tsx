import React from "react";
import { Composition } from "remotion";
import { LyricVideo, lyricVideoProps } from "./LyricVideo";

// Defaults are the sample song (see ../README.md): the pipeline
// overrides the props — and width/height/fps/frames — per render.
export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="LyricVideo"
      component={LyricVideo}
      durationInFrames={90}
      fps={15}
      width={540}
      height={960}
      defaultProps={lyricVideoProps}
    />
  );
};
