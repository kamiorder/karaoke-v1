/**
 * Karaoke System – basic starter logic
 * Agent should expand this to fully satisfy SPEC.md
 */

const player = document.getElementById("player");
const lyricsEl = document.getElementById("lyrics");
const statusEl = document.getElementById("status");
const audioInput = document.getElementById("audioFile");
const lrcInput = document.getElementById("lrcFile");
const volumeSlider = document.getElementById("volume");

let timedLyrics = []; // [{ time: number, text: string }]

// --- File loading ---
audioInput.addEventListener("change", (e) => {
  const file = e.target.files[0];
  if (!file) return;
  const url = URL.createObjectURL(file);
  player.src = url;
  statusEl.textContent = `Loaded audio: ${file.name}`;
});

lrcInput.addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  const text = await file.text();
  timedLyrics = parseLRC(text);
  renderLyrics();
  statusEl.textContent = `Loaded lyrics: ${file.name} (${timedLyrics.length} lines)`;
});

// --- Very simple LRC parser ---
function parseLRC(text) {
  const lines = [];
  const regex = /\[(\d{1,2}):(\d{2})(?:\.(\d{1,3}))?\](.*)/;
  text.split(/\r?\n/).forEach((line) => {
    const match = line.match(regex);
    if (match) {
      const min = parseInt(match[1], 10);
      const sec = parseInt(match[2], 10);
      const ms = match[3] ? parseInt(match[3].padEnd(3, "0"), 10) : 0;
      const time = min * 60 + sec + ms / 1000;
      const content = match[4].trim();
      if (content) lines.push({ time, text: content });
    }
  });
  return lines.sort((a, b) => a.time - b.time);
}

function renderLyrics() {
  if (timedLyrics.length === 0) {
    lyricsEl.innerHTML = `<p class="lyric-line">No lyrics loaded</p>`;
    return;
  }
  lyricsEl.innerHTML = timedLyrics
    .map((l, i) => `<p class="lyric-line" data-index="${i}">${escapeHtml(l.text)}</p>`)
    .join("");
}

function escapeHtml(str) {
  return str
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// --- Playback controls ---
document.getElementById("btnPlay").addEventListener("click", () => player.play());
document.getElementById("btnPause").addEventListener("click", () => player.pause());
document.getElementById("btnStop").addEventListener("click", () => {
  player.pause();
  player.currentTime = 0;
  updateActiveLyric(-1);
});

volumeSlider.addEventListener("input", (e) => {
  player.volume = parseFloat(e.target.value);
});

// --- Lyric sync ---
player.addEventListener("timeupdate", () => {
  const t = player.currentTime;
  let activeIndex = -1;
  for (let i = 0; i < timedLyrics.length; i++) {
    if (t >= timedLyrics[i].time) activeIndex = i;
    else break;
  }
  updateActiveLyric(activeIndex);
});

function updateActiveLyric(index) {
  const nodes = lyricsEl.querySelectorAll(".lyric-line");
  nodes.forEach((node, i) => {
    if (i === index) {
      node.classList.add("active");
      node.scrollIntoView({ behavior: "smooth", block: "center" });
    } else {
      node.classList.remove("active");
    }
  });
}
