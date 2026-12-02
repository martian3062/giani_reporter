import { useEffect, useRef } from "react";
import { currentTheme, useTheme } from "../theme";

/**
 * Full-viewport animated WebGL gradient that glass panels blur over.
 * Light: soft pastel colour blobs. Dark: a matte near-black field with faint
 * glows, so panels stay readable. Falls back to the CSS gradient on the
 * container when WebGL is unavailable, and renders a single still frame when
 * the user prefers reduced motion.
 */
const FRAGMENT = `
precision mediump float;
uniform vec2 u_res;
uniform float u_time;
uniform float u_dark;

float blob(vec2 uv, vec2 c, float r) {
  return smoothstep(r, 0.0, length(uv - c));
}

void main() {
  vec2 uv = gl_FragCoord.xy / u_res.xy;
  uv.x *= u_res.x / u_res.y;
  float t = u_time * 0.06;
  vec3 base = mix(vec3(0.965, 0.945, 0.985), vec3(0.043, 0.043, 0.051), u_dark);
  // Colours are blended into the base (not added), so pastel tints show on the
  // light page instead of clipping to white. Dark uses a faint glow.
  float k = mix(0.26, 0.14, u_dark);
  vec3 col = base;
  col = mix(col, vec3(1.00, 0.42, 0.33), blob(uv, vec2(0.25 + 0.18 * sin(t * 1.3), 0.30 + 0.12 * cos(t * 1.1)), 0.80) * k);
  col = mix(col, vec3(0.43, 0.58, 1.00), blob(uv, vec2(1.25 + 0.22 * cos(t * 0.9), 0.75 + 0.15 * sin(t * 1.4)), 0.90) * k);
  col = mix(col, vec3(0.98, 0.80, 0.35), blob(uv, vec2(0.85 + 0.25 * sin(t * 0.7), 0.05 + 0.10 * cos(t)), 0.75) * k * 0.9);
  col = mix(col, vec3(0.70, 0.45, 0.95), blob(uv, vec2(1.70 + 0.15 * cos(t * 1.2), 0.20 + 0.18 * sin(t * 0.8)), 0.70) * k * 0.8);
  float grain = fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453) * mix(0.025, 0.012, u_dark);
  gl_FragColor = vec4(max(col - grain, vec3(0.0)), 1.0);
}`;

const VERTEX = `attribute vec2 p; void main() { gl_Position = vec4(p, 0.0, 1.0); }`;

export function ShaderBackground() {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const redraw = useRef<() => void>(() => undefined);
  const [theme] = useTheme();

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    const gl = canvas.getContext("webgl", { antialias: false, premultipliedAlpha: false });
    if (!gl) return;

    const compile = (type: number, source: string) => {
      const shader = gl.createShader(type)!;
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      return shader;
    };
    const program = gl.createProgram()!;
    gl.attachShader(program, compile(gl.VERTEX_SHADER, VERTEX));
    gl.attachShader(program, compile(gl.FRAGMENT_SHADER, FRAGMENT));
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return;
    gl.useProgram(program);

    const buffer = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    const loc = gl.getAttribLocation(program, "p");
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
    const uRes = gl.getUniformLocation(program, "u_res");
    const uTime = gl.getUniformLocation(program, "u_time");
    const uDark = gl.getUniformLocation(program, "u_dark");

    const resize = () => {
      const scale = Math.min(window.devicePixelRatio || 1, 1.5) * 0.5; // soft blobs: half-res is plenty
      canvas.width = Math.floor(window.innerWidth * scale);
      canvas.height = Math.floor(window.innerHeight * scale);
      gl.viewport(0, 0, canvas.width, canvas.height);
      gl.uniform2f(uRes, canvas.width, canvas.height);
    };
    resize();
    window.addEventListener("resize", resize);

    let frame = 0;
    let dark = currentTheme() === "dark" ? 1 : 0;
    const start = performance.now();
    const render = () => {
      const target = currentTheme() === "dark" ? 1 : 0;
      dark += (target - dark) * 0.12; // ease between palettes
      if (Math.abs(target - dark) < 0.002) dark = target;
      gl.uniform1f(uTime, reduce ? 20 : (performance.now() - start) / 1000);
      gl.uniform1f(uDark, dark);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
      return dark !== target;
    };
    const loop = () => {
      const settling = render();
      if ((!reduce || settling) && !document.hidden) frame = requestAnimationFrame(loop);
    };
    redraw.current = () => {
      cancelAnimationFrame(frame);
      loop();
    };
    const onVisibility = () => {
      cancelAnimationFrame(frame);
      if (!document.hidden) loop();
    };
    document.addEventListener("visibilitychange", onVisibility);
    loop();
    return () => {
      cancelAnimationFrame(frame);
      window.removeEventListener("resize", resize);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, []);

  // A theme change re-runs the loop so the palette eases over, even when still.
  useEffect(() => redraw.current(), [theme]);

  return (
    <div className="shader-bg" aria-hidden="true">
      <canvas ref={canvasRef} />
    </div>
  );
}
