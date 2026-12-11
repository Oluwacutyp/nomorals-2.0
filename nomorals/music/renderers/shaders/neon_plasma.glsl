// neon_plasma.glsl — the shader behind the lyric-video "shader" lighting.
//
// A real GLSL fragment shader (Shadertoy-style: uniform float u_time;
// uniform vec2 u_res; uniform float u_amp).  It runs as-is in any GLSL
// runtime (Shadertoy, glslViewer, a Kaggle GPU notebook, three.js
// ShaderMaterial) — and the Python side (ShaderDept in
// nomorals/music/lyric_video.py) evaluates the SAME equations with
// numpy, so the visual is identical in both worlds: one visual, two
// languages.  No video model anywhere in this file.

precision mediump float;

uniform float u_time;
uniform vec2  u_res;
uniform float u_amp;      // 0..1, the audio amplitude at this moment
uniform vec3  u_colA;     // deep colour  (default #0b0014)
uniform vec3  u_colB;     // neon colour  (default #ff2e88)

// Cheap value-noise hash (no textures needed).
float hash21(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}

float fbm(vec2 p) {
    float v = 0.0;
    float a = 0.5;
    for (int i = 0; i < 4; i++) {
        v += a * hash21(p);
        p = p * 2.03 + vec2(17.3, 9.1);
        a *= 0.5;
    }
    return v;
}

void main() {
    vec2 uv = gl_FragCoord.xy / u_res;
    vec2 p = uv - 0.5;
    p.x *= u_res.x / u_res.y;

    // Plasma field: two travelling waves + fbm, breathing with the beat.
    float t = u_time * 0.35;
    float w = sin(p.x * 3.0 + t)
            + sin(p.y * 4.0 - t * 1.3)
            + sin((p.x + p.y) * 5.0 + t * 0.7);
    float n = fbm(p * 2.0 + vec2(t * 0.2, -t * 0.15));
    float field = 0.5 + 0.5 * sin(w + n * 4.0);

    // Beat pulse: the whole field lifts with the amplitude.
    field = clamp(field * (0.85 + 0.45 * u_amp), 0.0, 1.0);

    // Vertical gradient, deep at the top, neon at the bottom.
    vec3 col = mix(u_colA, u_colB, uv.y);
    col = mix(col, u_colB, field * 0.55);

    // Vignette so the lyrics stay readable.
    float vig = smoothstep(1.1, 0.35, length(p));
    col *= 0.55 + 0.45 * vig;

    gl_FragColor = vec4(col, 1.0);
}
