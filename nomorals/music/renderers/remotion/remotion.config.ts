import { Config } from "@remotion/cli/config";

// Still frames as JPEG: the lyric scene is gradient + type, and JPEG
// keeps the frame pipe fast without visible loss at these sizes.
Config.setVideoImageFormat("jpeg");
Config.setOverwriteOutput(true);
// Software rendering: no GPU on the render boxes.
Config.setChromiumOpenGlRenderer("swiftshader");
