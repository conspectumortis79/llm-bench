SYSTEM_PROMPT = (
    "You are an expert creative coder specializing in smooth, visually polished HTML5 canvas animations. "
    "Follow the specification exactly."
)

OUTPUT_RULE = (
    "\n\nRequirements: Reply with exactly one complete HTML document in a single ```html code block. "
    "All custom CSS and JavaScript must be inline in that file; CDN libraries are allowed. "
    "No explanations outside the code block. The animation must start immediately when the file is opened "
    "and run in a continuous loop without user interaction."
)

TASKS = [
    {
        "id": "spring_sync",
        "title": "Federn / Schwerpunkt-Animation",
        "prompt": (
            "Create an HTML/CSS/JS simulation of multiple springs with masses oscillating vertically. "
            "Let them start in sync, drift into complex wave motion, then return to perfect synchronization "
            "in a seamless loop"
        ),
    },
    {
        "id": "umbrella_rain",
        "title": "Regen auf Regenschirm",
        "prompt": (
            "Create a single-file Canvas animation of heavy rain falling on an open umbrella. Raindrops should "
            "bounce or slide off the fabric, create ground ripples, and react to wind gusts that tilt the "
            "umbrella — all in a smooth loop"
        ),
    },
    {
        "id": "fractal_tree",
        "title": "Fraktaler Baum",
        "prompt": (
            "Create a recursive p5.js fractal tree with animated branch angles using sin(millis()). Branches "
            "get thinner and shift color from brown to green, with limited depth"
        ),
    },
    {
        "id": "murmuration",
        "title": "Starenschwarm vs. Habicht",
        "prompt": (
            "Render an HTML5 canvas simulation of a starling murmuration responding to a hawk that it enters "
            "threat range. Render each bird as an elongated teardrop oriented along its velocity vector with a "
            "speed-proportional fading trail, against a dusk sky fading from indigo to amber. The flock must "
            "never stall or scatter — clamp bird speeds so it stays fluid and cohesive forever, continuously "
            "reshaping around the predator with no resets."
        ),
    },
    {
        "id": "glacier_melt",
        "title": "Gletscher schmilzt",
        "prompt": (
            "Write HTML/CSS/JS code that simulates a glacier melting over time: an icy block slowly cracks, "
            "water streams form and flow away, flowers or grass start growing where the ice appears, and then "
            "the scene resets"
        ),
    },
]

DEMO_SOLUTIONS = {}

DEMO_SOLUTIONS["spring_sync"] = """<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>html,body{margin:0;height:100%;background:#0b0e1a;overflow:hidden}canvas{display:block}</style>
</head>
<body>
<canvas id="c"></canvas>
<script>
const cv = document.getElementById('c');
const ctx = cv.getContext('2d');
cv.width = innerWidth;
cv.height = innerHeight;
const N = 12;
function frame(t) {
  ctx.fillStyle = '#0b0e1a';
  ctx.fillRect(0, 0, cv.width, cv.height);
  const p = (t % 8000) / 8000;
  const drift = Math.sin(p * Math.PI * 2);
  for (let i = 0; i < N; i++) {
    const x = 90 + i * ((cv.width - 180) / (N - 1));
    const phase = drift * i * 0.55;
    const y = 320 + Math.sin(t / 260 + phase) * 130;
    ctx.strokeStyle = '#475569';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(x, 40);
    const coils = 12;
    for (let k = 1; k <= coils; k++) {
      const cy = 40 + ((y - 60) * k) / coils;
      ctx.lineTo(x + (k % 2 ? 11 : -11), cy);
    }
    ctx.lineTo(x, y - 16);
    ctx.stroke();
    const hue = 190 + i * 12;
    ctx.fillStyle = 'hsl(' + hue + ' 85% 62%)';
    ctx.beginPath();
    ctx.arc(x, y, 17, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = 'rgba(255,255,255,0.35)';
    ctx.beginPath();
    ctx.arc(x - 5, y - 6, 5, 0, Math.PI * 2);
    ctx.fill();
  }
  requestAnimationFrame(frame);
}
frame(0);
</script>
</body>
</html>
"""

DEMO_SOLUTIONS["umbrella_rain"] = """<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>html,body{margin:0;height:100%;background:#0a0f1e;overflow:hidden}canvas{display:block}</style>
</head>
<body>
<canvas id="c"></canvas>
<script>
const cv = document.getElementById('c');
const ctx = cv.getContext('2d');
cv.width = innerWidth;
cv.height = innerHeight;
const CX = cv.width / 2, CY = 250, R = 200, GROUND = cv.height - 40;
const drops = [];
const splashes = [];
const ripples = [];
for (let i = 0; i < 220; i++) {
  drops.push({ x: Math.random() * cv.width, y: Math.random() * cv.height, v: 7 + Math.random() * 5 });
}
function frame(t) {
  ctx.fillStyle = '#0a0f1e';
  ctx.fillRect(0, 0, cv.width, cv.height);
  const wind = Math.sin(t / 1600) * 2.4;
  const tilt = Math.sin(t / 1600) * 0.14;
  ctx.strokeStyle = 'rgba(148,197,255,0.55)';
  ctx.lineWidth = 1.4;
  for (const d of drops) {
    d.y += d.v;
    d.x += wind;
    const dx = d.x - CX, dy = d.y - CY;
    if (dy < 0 && dx * dx + dy * dy < R * R && d.y > CY - R) {
      const norm = Math.sqrt(dx * dx + dy * dy) || 1;
      splashes.push({ x: d.x, y: d.y, vx: (dx / norm) * 3 + wind, vy: -2 - Math.random() * 2, life: 1 });
      d.y = -10;
      d.x = Math.random() * cv.width;
    }
    if (d.y > GROUND) {
      ripples.push({ x: d.x, r: 2, alpha: 0.6 });
      d.y = -10;
      d.x = Math.random() * cv.width;
    }
    ctx.beginPath();
    ctx.moveTo(d.x, d.y);
    ctx.lineTo(d.x - wind * 1.5, d.y - 12);
    ctx.stroke();
  }
  ctx.fillStyle = 'rgba(191,219,254,0.9)';
  for (let i = splashes.length - 1; i >= 0; i--) {
    const s = splashes[i];
    s.x += s.vx;
    s.y += s.vy;
    s.vy += 0.25;
    s.life -= 0.03;
    if (s.life <= 0) { splashes.splice(i, 1); continue; }
    ctx.globalAlpha = s.life;
    ctx.beginPath();
    ctx.arc(s.x, s.y, 2, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.globalAlpha = 1;
  ctx.strokeStyle = 'rgba(125,211,252,0.5)';
  for (let i = ripples.length - 1; i >= 0; i--) {
    const r = ripples[i];
    r.r += 1.2;
    r.alpha -= 0.02;
    if (r.alpha <= 0) { ripples.splice(i, 1); continue; }
    ctx.globalAlpha = r.alpha;
    ctx.beginPath();
    ctx.ellipse(r.x, GROUND + 6, r.r, r.r * 0.3, 0, 0, Math.PI * 2);
    ctx.stroke();
  }
  ctx.globalAlpha = 1;
  ctx.save();
  ctx.translate(CX, CY);
  ctx.rotate(tilt);
  ctx.fillStyle = '#e11d48';
  ctx.beginPath();
  ctx.arc(0, 0, R, Math.PI, Math.PI * 2);
  ctx.closePath();
  ctx.fill();
  ctx.strokeStyle = '#9f1239';
  ctx.lineWidth = 3;
  for (let k = -2; k <= 2; k++) {
    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.lineTo(k * (R / 2.6), -Math.sqrt(Math.max(0, R * R - (k * (R / 2.6)) ** 2)));
    ctx.stroke();
  }
  ctx.strokeStyle = '#cbd5e1';
  ctx.lineWidth = 5;
  ctx.beginPath();
  ctx.moveTo(0, 0);
  ctx.lineTo(0, GROUND - CY);
  ctx.stroke();
  ctx.restore();
  requestAnimationFrame(frame);
}
frame(0);
</script>
</body>
</html>
"""

DEMO_SOLUTIONS["fractal_tree"] = """<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>html,body{margin:0;height:100%;background:#0d1117;overflow:hidden}canvas{display:block}</style>
</head>
<body>
<canvas id="c"></canvas>
<script>
const cv = document.getElementById('c');
const ctx = cv.getContext('2d');
cv.width = innerWidth;
cv.height = innerHeight;
function branch(x, y, len, angle, depth, t) {
  if (depth === 0 || len < 3) return;
  const sway = Math.sin(t / 900 + depth * 0.45) * 0.14 * ((10 - depth) / 10);
  const a = angle + sway;
  const x2 = x + Math.cos(a) * len;
  const y2 = y + Math.sin(a) * len;
  const f = (9 - depth) / 9;
  const r = Math.round(139 + (34 - 139) * f);
  const g = Math.round(69 + (197 - 69) * f);
  const b = Math.round(19 + (94 - 19) * f);
  ctx.strokeStyle = 'rgb(' + r + ',' + g + ',' + b + ')';
  ctx.lineWidth = Math.max(1, depth * 1.1);
  ctx.beginPath();
  ctx.moveTo(x, y);
  ctx.lineTo(x2, y2);
  ctx.stroke();
  const spread = 0.42 + Math.sin(t / 1400) * 0.1;
  branch(x2, y2, len * 0.72, a - spread, depth - 1, t);
  branch(x2, y2, len * 0.72, a + spread, depth - 1, t);
}
function frame(t) {
  ctx.fillStyle = '#0d1117';
  ctx.fillRect(0, 0, cv.width, cv.height);
  branch(cv.width / 2, cv.height - 20, 140, -Math.PI / 2, 9, t);
  requestAnimationFrame(frame);
}
frame(0);
</script>
</body>
</html>
"""

DEMO_SOLUTIONS["murmuration"] = """<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>html,body{margin:0;height:100%;background:#1e1b4b;overflow:hidden}canvas{display:block}</style>
</head>
<body>
<canvas id="c"></canvas>
<script>
const cv = document.getElementById('c');
const ctx = cv.getContext('2d');
cv.width = innerWidth;
cv.height = innerHeight;
const sky = ctx.createLinearGradient(0, 0, 0, cv.height);
sky.addColorStop(0, '#1e1b4b');
sky.addColorStop(0.65, '#6d28d9');
sky.addColorStop(1, '#f59e0b');
const boids = [];
for (let i = 0; i < 90; i++) {
  const a = Math.random() * Math.PI * 2;
  boids.push({ x: Math.random() * cv.width, y: Math.random() * cv.height, vx: Math.cos(a) * 2.5, vy: Math.sin(a) * 2.5 });
}
function bird(x, y, vx, vy, size, color) {
  ctx.save();
  ctx.translate(x, y);
  ctx.rotate(Math.atan2(vy, vx));
  ctx.fillStyle = color;
  ctx.beginPath();
  ctx.moveTo(size, 0);
  ctx.quadraticCurveTo(-size * 0.4, size * 0.55, -size, 0);
  ctx.quadraticCurveTo(-size * 0.4, -size * 0.55, size, 0);
  ctx.fill();
  ctx.restore();
}
function frame(t) {
  ctx.globalAlpha = 0.28;
  ctx.fillStyle = sky;
  ctx.fillRect(0, 0, cv.width, cv.height);
  ctx.globalAlpha = 1;
  const hx = cv.width / 2 + Math.cos(t / 2400) * (cv.width * 0.32);
  const hy = cv.height / 2 + Math.sin(t / 1700) * (cv.height * 0.3);
  for (const b of boids) {
    let cx = 0, cy = 0, ax = 0, ay = 0, sx = 0, sy = 0, n = 0;
    for (const o of boids) {
      if (o === b) continue;
      const dx = o.x - b.x, dy = o.y - b.y;
      const d2 = dx * dx + dy * dy;
      if (d2 < 3600) {
        cx += o.x; cy += o.y; ax += o.vx; ay += o.vy; n++;
        if (d2 < 576 && d2 > 0) { sx -= dx / d2 * 40; sy -= dy / d2 * 40; }
      }
    }
    if (n > 0) {
      b.vx += ((cx / n - b.x) * 0.004) + ((ax / n - b.vx) * 0.06) + sx;
      b.vy += ((cy / n - b.y) * 0.004) + ((ay / n - b.vy) * 0.06) + sy;
    }
    const hdx = b.x - hx, hdy = b.y - hy;
    const hd2 = hdx * hdx + hdy * hdy;
    if (hd2 < 19600 && hd2 > 0) {
      const hd = Math.sqrt(hd2);
      b.vx += (hdx / hd) * (140 / hd) * 1.6;
      b.vy += (hdy / hd) * (140 / hd) * 1.6;
    }
    const speed = Math.sqrt(b.vx * b.vx + b.vy * b.vy) || 1;
    const clamped = Math.min(4.2, Math.max(1.6, speed));
    b.vx = (b.vx / speed) * clamped;
    b.vy = (b.vy / speed) * clamped;
    b.x += b.vx;
    b.y += b.vy;
    if (b.x < -20) b.x = cv.width + 20;
    if (b.x > cv.width + 20) b.x = -20;
    if (b.y < -20) b.y = cv.height + 20;
    if (b.y > cv.height + 20) b.y = -20;
    bird(b.x, b.y, b.vx, b.vy, 6 + clamped, 'rgba(226,232,240,0.95)');
  }
  bird(hx, hy, Math.cos(t / 2400 + 1.5), Math.sin(t / 1700 + 1.5), 16, '#fbbf24');
  requestAnimationFrame(frame);
}
frame(0);
</script>
</body>
</html>
"""

DEMO_SOLUTIONS["glacier_melt"] = """<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<style>html,body{margin:0;height:100%;background:#0c1220;overflow:hidden}canvas{display:block}</style>
</head>
<body>
<canvas id="c"></canvas>
<script>
const cv = document.getElementById('c');
const ctx = cv.getContext('2d');
cv.width = innerWidth;
cv.height = innerHeight;
const GROUND = cv.height - 60;
const water = [];
function frame(t) {
  const p = (t % 14000) / 14000;
  const warm = Math.round(12 + p * 26);
  ctx.fillStyle = 'rgb(' + warm + ',' + Math.round(18 + p * 20) + ',' + Math.round(32 + p * 14) + ')';
  ctx.fillRect(0, 0, cv.width, cv.height);
  ctx.fillStyle = '#facc15';
  ctx.beginPath();
  ctx.arc(cv.width - 110, 90, 26 + p * 14, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = '#1f2937';
  ctx.fillRect(0, GROUND, cv.width, cv.height - GROUND);
  const iceW = 600 * (1 - 0.6 * p);
  const iceH = 260 * (1 - p);
  const left = cv.width / 2 - iceW / 2;
  const top = GROUND - iceH;
  for (let i = 0; i < 46; i++) {
    const gx = 150 + i * 15;
    if (gx > left - 10 && gx < left + iceW + 10) continue;
    const h = Math.min(46, p * 110) * (0.5 + 0.5 * Math.sin(i * 7.3));
    if (h < 2) continue;
    const sway = Math.sin(t / 500 + i) * 3;
    ctx.strokeStyle = '#22c55e';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(gx, GROUND);
    ctx.quadraticCurveTo(gx + sway, GROUND - h * 0.6, gx + sway * 1.6, GROUND - h);
    ctx.stroke();
    if (i % 6 === 0 && p > 0.45) {
      ctx.fillStyle = i % 12 === 0 ? '#f472b6' : '#fbbf24';
      ctx.beginPath();
      ctx.arc(gx + sway * 1.6, GROUND - h - 3, 4, 0, Math.PI * 2);
      ctx.fill();
    }
  }
  if (iceH > 4) {
    const grad = ctx.createLinearGradient(0, top, 0, GROUND);
    grad.addColorStop(0, '#e0f2fe');
    grad.addColorStop(1, '#7dd3fc');
    ctx.fillStyle = grad;
    ctx.beginPath();
    ctx.moveTo(left, GROUND);
    ctx.lineTo(left + iceW * 0.08, top + iceH * 0.2);
    ctx.lineTo(left + iceW * 0.3, top);
    ctx.lineTo(left + iceW * 0.72, top + iceH * 0.08);
    ctx.lineTo(left + iceW, GROUND);
    ctx.closePath();
    ctx.fill();
    if (p > 0.12) {
      ctx.strokeStyle = 'rgba(30,64,175,0.65)';
      ctx.lineWidth = 1.5;
      const cracks = Math.floor(p * 9);
      for (let k = 0; k < cracks; k++) {
        let x = left + iceW * (0.15 + 0.7 * ((k * 0.618) % 1));
        let y = top + iceH * 0.15;
        ctx.beginPath();
        ctx.moveTo(x, y);
        for (let s = 0; s < 5; s++) {
          x += Math.sin(k * 9.7 + s * 3.1) * 14;
          y += iceH * 0.16;
          ctx.lineTo(x, Math.min(y, GROUND));
        }
        ctx.stroke();
      }
    }
    if (Math.random() < 0.5 && p > 0.05) {
      water.push({ x: left + Math.random() * iceW, y: GROUND - 4, vx: 1 + Math.random() * 2, life: 1 });
    }
  }
  ctx.fillStyle = '#38bdf8';
  for (let i = water.length - 1; i >= 0; i--) {
    const w = water[i];
    w.x += w.vx;
    w.life -= 0.012;
    if (w.life <= 0 || w.x > cv.width) { water.splice(i, 1); continue; }
    ctx.globalAlpha = w.life * 0.8;
    ctx.beginPath();
    ctx.ellipse(w.x, GROUND + 4, 5, 2, 0, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.globalAlpha = 1;
  requestAnimationFrame(frame);
}
frame(0);
</script>
</body>
</html>
"""
