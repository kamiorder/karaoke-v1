import { api, escapeHtml, activeLyricIndex, renderOverlay, bindSeekTimeline } from "./common.js";

const $ = (id) => document.getElementById(id);

const state = {
  tracks: [],
  lines: [],
  offset: 0,
  currentId: null,
};

async function loadCompleted() {
  const data = await api("/api/tracks?status=completed");
  state.tracks = data.tracks || [];
  const root = $("trackCards");
  if (!state.tracks.length) {
    root.innerHTML = `<p class="muted">No completed tracks yet. Ask admin to download, match, and complete a track.</p>`;
    return;
  }
  root.innerHTML = state.tracks
    .map(
      (t) => `<div class="track-card" data-id="${escapeHtml(t.id)}">
        <h3>${escapeHtml(t.title)}</h3>
        <p>${escapeHtml(t.artist || "Unknown artist")}</p>
      </div>`
    )
    .join("");
  root.querySelectorAll(".track-card").forEach((card) => {
    card.addEventListener("click", () => playTrack(card.dataset.id));
  });
}

async function playTrack(trackId) {
  $("playStatus").textContent = "Loading…";
  $("playStatus").classList.remove("error");
  try {
    const data = await api(`/api/tracks/${trackId}/playback`);
    state.currentId = trackId;
    state.lines = data.lyrics.lines || [];
    state.offset = data.offset || 0;
    $("nowPlaying").textContent = `${data.track.title} – ${data.track.artist || ""}`;
    const video = $("player");
    video.src = data.video.url;
    video.load();
    await video.play().catch(() => {
      /* autoplay may be blocked; user can press Play */
    });
    $("playStatus").textContent = "Ready";
    $("playStatus").classList.add("ok");
  } catch (e) {
    $("playStatus").textContent = e.message;
    $("playStatus").classList.add("error");
  }
}

const video = $("player");
const overlay = $("overlay");

video.addEventListener("timeupdate", () => {
  const idx = activeLyricIndex(state.lines, video.currentTime, state.offset);
  renderOverlay(overlay, state.lines, idx);
});
video.addEventListener("seeked", () => {
  const idx = activeLyricIndex(state.lines, video.currentTime, state.offset);
  renderOverlay(overlay, state.lines, idx);
});

const btnPlayPause = $("btnPlayPause");
function syncPlayPauseLabel() {
  const paused = video.paused;
  btnPlayPause.textContent = paused ? "▶" : "⏸";
  btnPlayPause.setAttribute("aria-label", paused ? "Play" : "Pause");
  btnPlayPause.title = paused ? "Play" : "Pause";
}
btnPlayPause.addEventListener("click", () => {
  if (video.paused) video.play();
  else video.pause();
});
video.addEventListener("play", syncPlayPauseLabel);
video.addEventListener("pause", syncPlayPauseLabel);
video.addEventListener("ended", syncPlayPauseLabel);
syncPlayPauseLabel();

$("volume").addEventListener("input", (e) => {
  video.volume = parseFloat(e.target.value);
});
video.volume = 0.8;
bindSeekTimeline(video, $("seek"), $("timeCurrent"), $("timeRemaining"));

(async function init() {
  try {
    await loadCompleted();
  } catch (e) {
    $("listStatus").textContent = "Cannot reach server: " + e.message;
    $("listStatus").classList.add("error");
  }
})();
