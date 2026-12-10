"use client";

import { useEffect, useRef } from "react";

/*
 * Dither: a domain-warped flow field quantised to four inks with an 8x8 Bayer matrix.
 * Written from the public description of ScrollShaders' "Bayer Drift" (the source is behind
 * their Pro plan, so this is an original implementation of the same technique).
 *
 * The canvas renders at 1/pixel of the element's size and is upscaled with nearest-neighbour
 * sampling, so every dither cell is a crisp square and the GPU cost stays tiny.
 * Inks come from CSS variables (--dither-0..3) so the shader follows light and dark mode.
 * It only animates while on screen, and draws a single still frame under reduced motion.
 */

const VERT = `#version 300 es
in vec2 a_pos;
void main() { gl_Position = vec4(a_pos, 0.0, 1.0); }`;

const FRAG = `#version 300 es
precision highp float;
uniform vec2 u_res;
uniform float u_time;
uniform float u_seed;
uniform float u_scale;
uniform float u_bias;
uniform vec3 u_ink0;
uniform vec3 u_ink1;
uniform vec3 u_ink2;
uniform vec3 u_ink3;
out vec4 outColor;

float hash(vec2 p) {
  p = fract(p * vec2(123.34, 456.21) + u_seed);
  p += dot(p, p + 45.32);
  return fract(p.x * p.y);
}
float noise(vec2 p) {
  vec2 i = floor(p), f = fract(p);
  vec2 u = f * f * (3.0 - 2.0 * f);
  return mix(mix(hash(i), hash(i + vec2(1, 0)), u.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), u.x), u.y);
}
float fbm(vec2 p) {
  float v = 0.0, a = 0.5;
  mat2 r = mat2(0.8, 0.6, -0.6, 0.8);
  for (int i = 0; i < 5; i++) { v += a * noise(p); p = r * p * 2.02; a *= 0.5; }
  return v;
}
// Classic 8x8 ordered-dither threshold: bit-interleave of (x xor y) and x, reversed.
float bayer8(ivec2 p) {
  int x = p.x & 7, y = p.y & 7, xy = x ^ y;
  int v = ((xy & 1) << 5) | ((x & 1) << 4) | ((xy & 2) << 2) | ((x & 2) << 1) | ((xy & 4) >> 1) | ((x & 4) >> 2);
  return (float(v) + 0.5) / 64.0;
}
void main() {
  vec2 uv = gl_FragCoord.xy / u_res;
  vec2 p = vec2(uv.x * u_res.x / u_res.y, uv.y) * u_scale;
  float t = u_time * 0.045;
  vec2 q = vec2(fbm(p + vec2(0.0, t)), fbm(p + vec2(5.2, 1.3) - t));
  vec2 r = vec2(fbm(p + 3.6 * q + vec2(1.7, 9.2) + t * 1.3), fbm(p + 3.6 * q + vec2(8.3, 2.8) - t));
  float v = fbm(p + 3.2 * r);
  // Composition: a soft diagonal so each panel has a light side and a dense side.
  v = clamp(v * 1.15 + (uv.x * 0.35 - uv.y * 0.25) * u_bias - 0.08, 0.0, 1.0);
  float level = v * 3.0;
  float base = floor(level);
  float step = fract(level) > bayer8(ivec2(gl_FragCoord.xy)) ? 1.0 : 0.0;
  float idx = clamp(base + step, 0.0, 3.0);
  vec3 c = idx < 0.5 ? u_ink0 : idx < 1.5 ? u_ink1 : idx < 2.5 ? u_ink2 : u_ink3;
  outColor = vec4(c, 1.0);
}`;

function parseColor(value: string): [number, number, number] {
  const hex = value.trim().replace("#", "");
  if (/^[0-9a-f]{6}$/i.test(hex)) {
    return [0, 2, 4].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255) as [number, number, number];
  }
  const m = value.match(/[\d.]+/g);
  if (m && m.length >= 3) return [Number(m[0]) / 255, Number(m[1]) / 255, Number(m[2]) / 255];
  return [0.5, 0.5, 0.5];
}

export type DitherProps = {
  /** Changes the pattern, so each panel looks different */
  seed?: number;
  /** Zoom of the flow field: higher is busier */
  scale?: number;
  /** Strength of the diagonal light-to-dense gradient */
  bias?: number;
  /** Size of one dither cell in CSS pixels */
  pixel?: number;
  className?: string;
};

export function Dither({ seed = 1, scale = 2.2, bias = 1, pixel = 3, className }: DitherProps) {
  const ref = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const gl = canvas.getContext("webgl2", { antialias: false, alpha: false, preserveDrawingBuffer: false });
    if (!gl) {
      canvas.dataset.fallback = "";
      return;
    }

    const compile = (type: number, src: string) => {
      const s = gl.createShader(type)!;
      gl.shaderSource(s, src);
      gl.compileShader(s);
      return s;
    };
    const prog = gl.createProgram()!;
    gl.attachShader(prog, compile(gl.VERTEX_SHADER, VERT));
    gl.attachShader(prog, compile(gl.FRAGMENT_SHADER, FRAG));
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
      canvas.dataset.fallback = "";
      return;
    }
    gl.useProgram(prog);
    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    const loc = gl.getAttribLocation(prog, "a_pos");
    gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);

    const u = (n: string) => gl.getUniformLocation(prog, n);
    const uRes = u("u_res"), uTime = u("u_time");
    gl.uniform1f(u("u_seed"), seed * 0.137);
    gl.uniform1f(u("u_scale"), scale);
    gl.uniform1f(u("u_bias"), bias);

    const setInks = () => {
      const style = getComputedStyle(canvas);
      for (let i = 0; i < 4; i++) {
        const [r, g, b] = parseColor(style.getPropertyValue(`--dither-${i}`) || "#888888");
        gl.uniform3f(u(`u_ink${i}`), r, g, b);
      }
    };

    const resize = () => {
      const rect = canvas.getBoundingClientRect();
      const w = Math.max(1, Math.round(rect.width / pixel));
      const h = Math.max(1, Math.round(rect.height / pixel));
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
        gl.viewport(0, 0, w, h);
      }
      gl.uniform2f(uRes, w, h);
    };

    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)");
    const start = performance.now() - seed * 7000;
    let raf = 0;
    let visible = false;
    let last = 0;

    const draw = (now: number) => {
      gl.uniform1f(uTime, (now - start) / 1000);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    };
    const loop = (now: number) => {
      raf = 0;
      if (!visible || reduce.matches) return;
      // 30 fps is plenty for a slow drift and halves the work
      if (now - last >= 33) {
        last = now;
        draw(now);
      }
      raf = requestAnimationFrame(loop);
    };
    const kick = () => {
      if (reduce.matches) draw(start + 4000);
      else if (visible && !raf) raf = requestAnimationFrame(loop);
    };

    setInks();
    resize();
    draw(performance.now());

    const ro = new ResizeObserver(() => {
      resize();
      draw(performance.now());
    });
    ro.observe(canvas);
    const io = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      kick();
    });
    io.observe(canvas);
    const mo = new MutationObserver(() => {
      setInks();
      draw(performance.now());
    });
    mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    reduce.addEventListener("change", kick);

    return () => {
      if (raf) cancelAnimationFrame(raf);
      ro.disconnect();
      io.disconnect();
      mo.disconnect();
      reduce.removeEventListener("change", kick);
      gl.getExtension("WEBGL_lose_context")?.loseContext();
    };
  }, [seed, scale, bias, pixel]);

  return (
    <canvas
      ref={ref}
      aria-hidden="true"
      className={["sy-dither block h-full w-full", className].filter(Boolean).join(" ")}
    />
  );
}
