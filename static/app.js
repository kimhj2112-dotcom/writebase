const $ = (s) => document.querySelector(s);
const SOURCE_LABELS = { gemini: "Gemini", naver_api: "Naver API", ego: "Meta AI", claude: "Claude", drive: "구글 드라이브" };
const CAT_OF = {
  article: "기사원문", google_news: "구글뉴스", naver_news: "네이버", naver_blog: "네이버", naver_cafe: "네이버",
  naver_web: "네이버", youtube: "유튜브", comment: "댓글", threads: "쓰레드", instagram: "인스타그램",
};
let STEPS = [];
let current = null;
let filter = "전체";

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const safeUrl = (u) => (/^https?:\/\//i.test(u || "") ? u : "");
const link = (u, text) => (safeUrl(u) ? `<a href="${esc(u)}" target="_blank" rel="noopener">${text}</a>` : text);

async function init() {
  const cfg = await fetch("/api/config").then((r) => r.json());
  STEPS = cfg.steps;
  $("#sources").innerHTML = Object.entries(cfg.sources)
    .map(([k, on]) => `<li title="${on ? "연결됨" : "설정 안 됨 (.env 확인)"}"><span class="dot ${on ? "on" : ""}"></span>${SOURCE_LABELS[k] || k}</li>`)
    .join("");
  await loadArchive();
  // 주소 끝의 #id 로 들어오면 (새로고침 등) 그 기록을 바로 연다
  const id = location.hash.slice(1);
  if (/^[0-9a-f]{12}$/.test(id)) openArchived(id);
}

$("#form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = { url: $("#url").value.trim(), topic: $("#topic").value.trim(), social_text: $("#social").value };
  const err = $("#formError");
  err.hidden = true;
  if (!body.url && !body.topic) {
    err.textContent = "기사 링크나 주제 중 하나는 입력해 주세요.";
    err.hidden = false;
    return;
  }
  $("#go").disabled = true;
  $("#go").textContent = "모으는 중…";
  $("#result").hidden = true;
  const res = await fetch("/api/research", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const data = await res.json();
  if (!res.ok) {
    err.textContent = data.error;
    err.hidden = false;
    resetButton();
    return;
  }
  $("#progress").hidden = false;
  poll(data.id);
});

function resetButton() {
  $("#go").disabled = false;
  $("#go").textContent = "재료 모으기";
}

async function poll(id) {
  const job = await fetch(`/api/research/${id}`).then((r) => r.json());
  renderSteps(job);
  if (job.status === "running") return setTimeout(() => poll(id), 1500);
  resetButton();
  current = job;
  if (job.error) {
    const err = $("#formError");
    err.textContent = job.error;
    err.hidden = false;
  }
  if (job.result || job.sources?.length) {
    renderResult(job);
    history.replaceState(null, "", `#${job.id}`);
  }
  loadArchive(); // 새 분석을 목록에 반영
}

/* ---------- 지난 분석 목록 ---------- */
const ARCHIVE_PAGE = 10;
let archive = [];
let archiveShown = ARCHIVE_PAGE;

const fmtDate = (sec) => {
  const d = new Date(sec * 1000);
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}.${p(d.getMonth() + 1)}.${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
};

async function loadArchive() {
  archive = (await fetch("/api/history").then((r) => r.json())).items;
  $("#archive").hidden = archive.length === 0;
  $("#archiveCount").textContent = archive.length ? `${archive.length}건` : "";
  renderArchive();
}

function renderArchive() {
  const q = $("#archiveFilter").value.trim().toLowerCase();
  const items = archive.filter((x) => !q || `${x.headline} ${x.topic}`.toLowerCase().includes(q));
  const shown = q ? items : items.slice(0, archiveShown);
  const activeId = current?.id;
  $("#archiveList").innerHTML = shown.map((x) => `
    <li data-id="${esc(x.id)}" class="${x.id === activeId ? "active" : ""}" tabindex="0" role="button" aria-label="${esc(x.headline)} 다시 보기">
      <span class="when">${fmtDate(x.created)}</span>
      <div class="body">
        <p class="headline-sm">${esc(x.headline)}</p>
        <span class="topic">${esc(x.topic)}</span>
      </div>
      <div class="badges">
        <span class="badge">자료 ${x.sources}</span>
        ${x.conflicts ? `<span class="badge warn">엇갈림 ${x.conflicts}</span>` : ""}
        ${x.status !== "done" ? `<span class="badge warn">정리 실패</span>` : ""}
        ${x.saved_path ? `<span class="badge drive" title="${esc(x.saved_path)}">드라이브 저장됨</span>` : ""}
      </div>
      <button class="del" type="button" title="기록 삭제" aria-label="기록 삭제">×</button>
    </li>`).join("") || `<li class="empty">찾는 기록이 없습니다.</li>`;
  $("#archiveMore").hidden = q || items.length <= archiveShown;
}

async function openArchived(id) {
  const res = await fetch(`/api/research/${id}`);
  if (!res.ok) return alert("기록을 불러오지 못했습니다.");
  current = await res.json();
  $("#formError").hidden = true;
  renderSteps(current);
  $("#progress").hidden = false;
  renderResult(current);
  renderArchive();
  history.replaceState(null, "", `#${id}`);
}

$("#archiveList").addEventListener("click", async (e) => {
  const li = e.target.closest("li[data-id]");
  if (!li) return;
  if (e.target.closest(".del")) {
    const title = li.querySelector(".headline-sm").textContent;
    if (!confirm(`"${title}" 기록을 삭제할까요?\n(구글 드라이브에 저장한 파일은 지워지지 않습니다)`)) return;
    await fetch(`/api/history/${li.dataset.id}`, { method: "DELETE" });
    if (current?.id === li.dataset.id) {
      $("#result").hidden = true;
      $("#progress").hidden = true;
      current = null;
      history.replaceState(null, "", location.pathname);
    }
    return loadArchive();
  }
  openArchived(li.dataset.id);
});
$("#archiveList").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && e.target.matches("li[data-id]")) openArchived(e.target.dataset.id);
});
$("#archiveFilter").addEventListener("input", renderArchive);
$("#archiveMore").addEventListener("click", () => {
  archiveShown += ARCHIVE_PAGE;
  renderArchive();
});

function renderSteps(job) {
  $("#topicLabel").textContent = job.topic || "주제 추출 중";
  $("#steps").innerHTML = STEPS.map(([key, label]) => {
    const s = job.steps[key] || {};
    const count = s.count != null ? `${s.count}건` : "";
    return `<li data-status="${s.status}"><span class="icon"></span><span class="name">${label}</span><span class="msg">${esc(s.message)}</span><span class="count">${count}</span></li>`;
  }).join("");
}

function renderResult(job) {
  const r = job.result;
  $("#result").hidden = false;
  if (r) {
    $("#headline").textContent = r.headline;
    $("#overview").textContent = r.overview;
  } else {
    // Claude 정리 실패 시에도 수집 자료는 표로 보여준다
    $("#headline").textContent = job.topic;
    $("#overview").textContent = "정리 단계가 실패해 수집 원자료를 그대로 보여줍니다.";
  }
  const rows = r ? r.rows : job.sources.map((s) => ({
    category: CAT_OF[s.source] || "웹검색", title: s.title, url: s.url, press: s.press, date: s.date, likes: s.likes,
    summary: s.content.slice(0, 240), unique_facts: [], differs: "",
  }));
  current.rows = rows;
  $("#saveStatus").hidden = true;
  if (job.saved_path) showSave(`저장됨 · ${job.saved_path}`);
  const cats = ["전체", ...new Set(rows.map((x) => x.category))];
  filter = "전체";
  $("#filters").innerHTML = cats.map((c) => `<button role="tab" aria-selected="${c === filter}" data-cat="${esc(c)}">${esc(c)}</button>`).join("");
  renderRows();

  $("#conflicts").innerHTML = r?.conflicts?.length
    ? r.conflicts.map((c) => `
      <div class="conflict">
        <h4>${esc(c.topic)}</h4>
        ${c.versions.map((v) => `
          <div class="version"><span class="claim">${esc(v.claim)}</span>
          <span class="by">${(v.sources || []).map((s) => link(s.url, esc(s.id + " " + s.title.slice(0, 40)))).join(" · ")}</span></div>`).join("")}
        ${c.note ? `<p class="note">${esc(c.note)}</p>` : ""}
      </div>`).join("")
    : `<p class="empty">출처 간에 엇갈리는 사실이 발견되지 않았습니다.</p>`;
  $("#common").innerHTML = (r?.common_facts || []).map((f) => `<li>${esc(f)}</li>`).join("") || `<li class="empty">—</li>`;
  $("#angles").innerHTML = (r?.angles || []).map((f) => `<li>${esc(f)}</li>`).join("") || `<li class="empty">—</li>`;

  $("#rawCount").textContent = job.sources.length;
  $("#raw").innerHTML = job.sources.map((s) => `
    <div class="raw-item"><span class="tag">${esc(CAT_OF[s.source] || s.source)}</span> <b>${esc(s.id)}</b> ${link(s.url, esc(s.title))}
    <div class="content">${esc(s.content)}</div></div>`).join("");
  $("#result").scrollIntoView({ behavior: "smooth" });
}

function renderRows() {
  const rows = current.rows.filter((x) => filter === "전체" || x.category === filter);
  $("#rows").innerHTML = rows.map((x) => {
    const meta = [x.press, x.date, x.likes ? `공감 ${x.likes}` : ""].filter(Boolean).join(" · ");
    const facts = x.unique_facts?.length ? `<ul>${x.unique_facts.map((f) => `<li>${esc(f)}</li>`).join("")}</ul>` : `<span class="none">—</span>`;
    return `<tr>
      <td><span class="tag" data-cat="${esc(x.category)}">${esc(x.category)}</span></td>
      <td>${link(x.url, `<span class="title">${esc(x.title)}</span>`)}<span class="meta">${esc(meta)}</span></td>
      <td>${esc(x.summary)}</td>
      <td>${facts}</td>
      <td>${x.differs ? `<div class="differs">${esc(x.differs)}</div>` : `<span class="none">—</span>`}</td>
    </tr>`;
  }).join("") || `<tr><td colspan="5" class="empty">해당 분류의 자료가 없습니다.</td></tr>`;
}

$("#filters").addEventListener("click", (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  filter = b.dataset.cat;
  document.querySelectorAll("#filters button").forEach((x) => x.setAttribute("aria-selected", x === b));
  renderRows();
});

// 복사·드라이브 저장 모두 서버의 같은 마크다운 보고서를 사용
$("#copyMd").addEventListener("click", async () => {
  const res = await fetch(`/api/research/${current.id}/markdown`);
  if (!res.ok) return showSave((await res.json()).error, true);
  await navigator.clipboard.writeText(await res.text());
  $("#copyMd").textContent = "복사됨";
  setTimeout(() => ($("#copyMd").textContent = "마크다운 복사"), 1500);
});

// http(LAN 주소)에서는 navigator.clipboard가 막혀 있어 예전 방식으로도 시도
async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const ta = Object.assign(document.createElement("textarea"), { value: text });
    ta.style.cssText = "position:fixed;opacity:0";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    ta.remove();
    return ok;
  }
}

$("#copyLink").addEventListener("click", async () => {
  if (!current) return;
  const res = await fetch(`/api/research/${current.id}/link`);
  const data = await res.json().catch(() => ({ error: "서버가 예전 버전입니다. 서버를 껐다 켜 주세요." }));
  if (!res.ok || data.error) return showSave(data.error, true);
  // 이 PC(127.0.0.1)에서 열었어도 다른 기기에서 열리게 LAN 주소를 우선
  const onThisPc = ["127.0.0.1", "localhost"].includes(location.hostname);
  const url = onThisPc ? data.lan || data.local : `${location.origin}/r/${current.id}`;
  if (!(await copyText(url))) return showSave(`복사하지 못했습니다. 직접 복사하세요 · ${url}`, true);
  showSave(`링크 복사됨 · ${url}${onThisPc && !data.lan ? " (이 PC에서만 열림)" : ""}`);
  $("#copyLink").textContent = "복사됨";
  setTimeout(() => ($("#copyLink").textContent = "링크 복사"), 1500);
});

$("#saveDrive").addEventListener("click", async () => {
  const btn = $("#saveDrive");
  btn.disabled = true;
  btn.querySelector("span").textContent = "저장 중…";
  try {
    const res = await fetch(`/api/research/${current.id}/save`, { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error);
    showSave(`저장됨 · 구글 드라이브/writebase/${data.name}`);
    current.saved_path = data.path;
    loadArchive();
  } catch (e) {
    showSave(`저장 실패: ${e.message}`, true);
  } finally {
    btn.disabled = false;
    btn.querySelector("span").textContent = "드라이브에 저장";
  }
});

/* ---------- TV로 전송 ---------- */
// 흐름: 버튼 → 결과를 '전송 대기'로 등록 → 같은 네트워크의 TV 목록 → TV 선택 → TV 브라우저에 자동으로 열기
// 실패하면 원인과 해결 방법, 바로 누를 수 있는 버튼(네트워크 허용·다시 시도·화면 미러링)을 보여준다.
let tvDevices = [];
let tvLastDevice = null;
let tvNetTimer = null;
let tvSetupAt = 0;
let tvNetBusy = false;
let tvScreen = null; // 이미지로 전송한 작업 (페이지 넘기기용)

async function api(url, opts) {
  // 서버가 꺼졌거나 예전 버전이면 JSON이 아닌 응답이 온다 → 안내 가능한 오류로 바꾼다
  let res;
  try {
    res = await fetch(url, opts);
  } catch {
    throw { title: "WRITEBASE 서버에 연결할 수 없습니다", steps: ["'WRITEBASE server' 창이 꺼져 있습니다. start-ego.bat을 다시 실행하세요."] };
  }
  const data = await res.json().catch(() => null);
  if (res.status === 404 && !data) {
    throw { title: "예전 버전의 서버가 실행 중입니다", steps: [
      "열려 있는 'WRITEBASE server' 창과 python app.py 창을 모두 닫으세요.",
      "start-ego.bat을 다시 실행한 뒤 이 페이지를 새로고침(F5)하세요."] };
  }
  if (!res.ok) throw { title: (data && data.error) || `오류 (${res.status})`, steps: [] };
  return data;
}

const postJSON = (url, body) => api(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });

$("#castTv").addEventListener("click", async () => {
  if (!current) return;
  const dlg = $("#tvDialog");
  if (!dlg.open) dlg.showModal();
  $("#tvNet").innerHTML = "";
  try {
    await postJSON("/api/tv/cast", { id: current.id });
    $("#tvSent").textContent = `“${$("#headline").textContent}”`;
  } catch (e) {
    $("#tvSent").textContent = "";
    return showTvError(e);
  }
  scanTvs();
  refreshTvNet();
  clearInterval(tvNetTimer);
  tvNetTimer = setInterval(refreshTvNet, 5000);
});
$("#tvDialog").addEventListener("close", () => clearInterval(tvNetTimer));

async function scanTvs() {
  $("#tvPanel").innerHTML = `<p class="tv-stage"><span class="spin">◐</span> 같은 와이파이의 TV를 찾는 중… (5초쯤 걸립니다)</p>`;
  let data;
  try {
    data = await api("/api/tv/devices");
  } catch (e) {
    return showTvError(e);
  }
  tvDevices = data.devices;
  if (!tvDevices.length) {
    return showTvError({
      title: "같은 와이파이에서 TV를 찾지 못했습니다",
      steps: [
        "TV가 켜져 있는지 확인하세요 (대기 모드면 보이지 않습니다).",
        "노트북과 TV가 같은 와이파이·핫스팟에 연결돼 있는지 확인하세요. 지금 노트북 주소: " + (data.local_ips.join(", ") || "없음"),
        "휴대폰 핫스팟은 기기 찾기 신호를 막기도 합니다. 아래 'IP 직접 입력'으로 연결하거나 화면 미러링을 쓰세요.",
      ],
      actions: [{ action: "rescan", label: "다시 찾기" }, { action: "mirror", label: "Windows 화면 미러링 열기 (Win+K)" }],
    });
  }
  const KIND = { samsung: "삼성 스마트 TV · 자동 연결", lg: "LG TV · 주소 직접 입력", cast: "크롬캐스트 · 브라우저 전송", other: "기타 기기" };
  $("#tvPanel").innerHTML = `
    <p class="kicker tv-list-title">연결할 TV를 고르세요</p>
    <ul class="tv-list">${tvDevices.map((d, i) => `
      <li><button type="button" class="tv-device" data-i="${i}">
        <span class="tv-dev-name">${esc(d.name || d.ip)}${d.showing ? ` <span class="badge">● 지금 표시 중</span>` : ""}</span>
        <span class="tv-dev-meta">${esc(KIND[d.kind])} · ${esc(d.model || d.maker || "")} · ${esc(d.ip)}</span>
      </button></li>`).join("")}
    </ul>
    <button type="button" class="btn btn-outline tv-rescan" data-action="rescan">다시 찾기</button>`;
}

async function refreshTvNet() {
  // 네트워크가 '공용'이면 TV가 노트북에 접속할 수 없으므로 미리 알려 준다
  // 확인에 몇 초 걸리므로 앞선 확인이 끝나기 전에는 겹쳐 부르지 않는다
  if (tvNetBusy) return;
  tvNetBusy = true;
  let info;
  try {
    info = await api("/api/tv/info");
  } catch {
    return;
  } finally {
    tvNetBusy = false;
  }
  const wifi = info.networks[0];
  if (!wifi) {
    $("#tvNet").innerHTML = `<p class="tv-state blocked">✕ 와이파이에 연결돼 있지 않습니다</p>`;
    return;
  }
  const pending = Date.now() - tvSetupAt < 60000;
  $("#tvNet").innerHTML = info.ready
    ? `<p class="tv-state">● ${esc(wifi.name)} · TV 접속 허용됨</p>`
    : `<p class="tv-state blocked">✕ ${esc(wifi.name)} · Windows가 '공용 네트워크'로 막고 있어 TV가 노트북에 접속할 수 없습니다
         <button class="btn btn-outline" data-action="allow" type="button" ${pending ? "disabled" : ""}>${pending ? "관리자 승인 창에서 '예'를 누르세요…" : "이 네트워크에서 TV 접속 허용"}</button></p>`;
}

async function connectTv(device) {
  tvLastDevice = device;
  const name = esc(device.name || device.ip);
  const STAGES = {
    starting: "연결 준비 중…",
    pairing: `${name}에 연결 중… <b>TV 화면에 '허용' 창이 뜨면 리모컨으로 [허용]을 누르세요.</b> (처음 한 번만)`,
    launching: "TV에서 인터넷 앱을 여는 중…",
    rendering: "TV용 화면을 만드는 중… (10초쯤 걸립니다)",
    waiting_tv: "TV가 결과 페이지를 여는 중… (최대 30초)",
  };
  let job;
  try {
    job = await postJSON("/api/tv/connect", { device });
  } catch (e) {
    return showTvError(e);
  }
  for (;;) {
    $("#tvPanel").innerHTML = `<p class="tv-stage"><span class="spin">◐</span> ${STAGES[job.stage] || "연결 중…"}</p>`;
    await new Promise((r) => setTimeout(r, 1000));
    try {
      job = await api(`/api/tv/connect/${job.id}`);
    } catch (e) {
      return showTvError(e);
    }
    if (job.status === "done" && job.mode === "screen") return showTvScreen(job);
    if (job.status === "done") {
      $("#tvPanel").innerHTML = `
        <div class="tv-ok"><p class="tv-ok-title">● ${name}에 표시했습니다</p>
        <p>TV 화면은 켜 둔 채로 두세요. 다음부터는 'TV로 전송'을 누르면 TV 화면이 바로 바뀝니다. 리모컨 ▲▼로 스크롤할 수 있습니다.</p></div>`;
      return;
    }
    if (job.status === "error") return showTvError(job.error);
  }
}

function showTvScreen(job) {
  tvScreen = job;
  $("#tvPanel").innerHTML = `
    <div class="tv-ok"><p class="tv-ok-title">● ${esc(job.device.name || job.device.ip)}에 표시했습니다 · ${job.page + 1} / ${job.pages}쪽</p>
    <p>아래 버튼으로 TV 화면을 넘기세요.</p>
    <div class="tv-actions">
      <button type="button" class="btn btn-outline" data-action="prev" ${job.page === 0 ? "disabled" : ""}>◀ 이전 쪽</button>
      <button type="button" class="btn btn-outline" data-action="next" ${job.page === job.pages - 1 ? "disabled" : ""}>다음 쪽 ▶</button>
    </div></div>`;
}

async function turnTvPage(delta) {
  $("#tvPanel").querySelectorAll("button").forEach((b) => { b.disabled = true; });
  try {
    const job = await postJSON("/api/tv/page", { id: tvScreen.id, delta });
    if (job.status === "error") return showTvError(job.error);
    showTvScreen(job);
  } catch (e) {
    showTvError(e);
  }
}

function showTvError(err) {
  const steps = err.steps || [];
  const actions = err.actions || [{ action: "rescan", label: "TV 다시 찾기" }];
  $("#tvPanel").innerHTML = `
    <div class="tv-error">
      <p class="tv-error-title">✕ ${esc(err.title || "연결하지 못했습니다")}</p>
      ${steps.length ? `<p class="kicker">해결 방법</p><ol>${steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ol>` : ""}
      ${err.detail ? `<p class="tv-detail">${esc(err.detail)}</p>` : ""}
      <div class="tv-actions">${actions.map((a) => `<button type="button" class="btn btn-outline" data-action="${esc(a.action)}">${esc(a.label)}</button>`).join("")}</div>
    </div>`;
}

$("#tvDialog").addEventListener("click", async (e) => {
  const dev = e.target.closest(".tv-device");
  if (dev) return connectTv(tvDevices[dev.dataset.i]);
  const b = e.target.closest("[data-action]");
  if (!b) return;
  const act = b.dataset.action;
  if (act === "prev" || act === "next") return turnTvPage(act === "next" ? 1 : -1);
  if (act === "rescan") return scanTvs();
  if (act === "retry") return tvLastDevice ? connectTv(tvLastDevice) : scanTvs();
  if (act === "mirror") {
    await postJSON("/api/tv/mirror").catch(showTvError);
    return;
  }
  if (act === "allow") {
    tvSetupAt = Date.now();
    b.disabled = true;
    b.textContent = "관리자 승인 창에서 '예'를 누르세요…";
    try {
      await postJSON("/api/tv/setup");
    } catch (err) {
      tvSetupAt = 0;
      showTvError(err);
    }
    setTimeout(refreshTvNet, 8000);
  }
});

$("#tvManual").addEventListener("submit", (e) => {
  e.preventDefault();
  const ip = $("#tvManualIp").value.trim();
  if (!/^\d{1,3}(\.\d{1,3}){3}$/.test(ip)) return showTvError({ title: "IP 주소 형식이 아닙니다", steps: ["예: 192.168.0.23"] });
  connectTv({ ip, name: ip, kind: "unknown" });
});

function showSave(msg, isError = false) {
  const el = $("#saveStatus");
  el.textContent = msg;
  el.classList.toggle("error", isError);
  el.hidden = false;
}

/* ---------- 글작성 메모지 ---------- */
// 오른쪽 아래에 붙어 있고, 검은 머리줄을 끌면 좌우로만 이동. 위치·접힘·작성 중인 글은 브라우저에 기억.
(() => {
  const memo = $("#memo"), handle = $("#memoHandle"), title = $("#memoTitle"), text = $("#memoText");
  const status = $("#memoStatus"), saveBtn = $("#memoSave"), toggle = $("#memoToggle");
  const KEY = "writebase.memo";
  const st = JSON.parse(localStorage.getItem(KEY) || "{}");
  const persist = () => localStorage.setItem(KEY, JSON.stringify(st));

  title.value = st.title || "";
  text.value = st.body || "";
  const setCollapsed = (on) => {
    memo.classList.toggle("collapsed", on);
    toggle.textContent = on ? "+" : "–";
    toggle.title = toggle.ariaLabel = on ? "펼치기" : "접기";
    st.collapsed = on;
    persist();
    place(st.right ?? 16);
  };

  const vw = () => document.documentElement.clientWidth; // 스크롤바 제외한 화면 폭
  // right: 화면 오른쪽 끝에서 떨어진 거리(px). 화면 밖으로 나가지 않게 제한.
  function place(right) {
    const max = Math.max(8, vw() - memo.offsetWidth - 8);
    memo.style.right = `${Math.min(Math.max(8, right), max)}px`;
  }

  let drag = null;
  handle.addEventListener("pointerdown", (e) => {
    if (e.target.closest("button")) return;
    drag = { x: e.clientX, right: memo.getBoundingClientRect().right };
    memo.classList.add("dragging");
    handle.setPointerCapture(e.pointerId);
  });
  handle.addEventListener("pointermove", (e) => {
    if (!drag) return;
    place(vw() - (drag.right + (e.clientX - drag.x)));
  });
  const end = () => {
    if (!drag) return;
    drag = null;
    memo.classList.remove("dragging");
    st.right = parseInt(memo.style.right, 10);
    persist();
  };
  handle.addEventListener("pointerup", end);
  handle.addEventListener("pointercancel", end);
  window.addEventListener("resize", () => place(st.right ?? 16));

  toggle.addEventListener("click", () => setCollapsed(!memo.classList.contains("collapsed")));
  for (const el of [title, text]) el.addEventListener("input", () => {
    st.title = title.value;
    st.body = text.value;
    persist();
  });

  const show = (msg, isError = false) => {
    status.textContent = msg;
    status.classList.toggle("error", isError);
  };

  /* 임시저장: 여러 개의 초안을 이 브라우저(localStorage)에 보관하고 다시 불러온다. */
  const DKEY = "writebase.memo.drafts";
  const draftsBox = $("#memoDrafts"), draftList = $("#memoDraftList");
  let drafts = JSON.parse(localStorage.getItem(DKEY) || "[]");
  const saveDrafts = () => localStorage.setItem(DKEY, JSON.stringify(drafts));
  const stamp = (t) => new Date(t).toLocaleString("ko-KR", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
  const findDraft = (id) => drafts.find((d) => d.id === id);
  // 작성 중인 내용이 임시저장본과 달라 불러오면 사라지는지
  const dirty = () => {
    const d = findDraft(st.draftId);
    if (!title.value.trim() && !text.value.trim()) return false;
    return !d || d.title !== title.value || d.body !== text.value;
  };

  function renderDrafts() {
    draftsBox.hidden = !drafts.length;
    $("#memoDraftCount").textContent = drafts.length;
    draftList.innerHTML = drafts.map((d) => `
      <li class="${d.id === st.draftId ? "active" : ""}">
        <button type="button" class="memo-draft-load" data-id="${d.id}" title="불러오기">
          <b>${esc(d.title.trim() || "(제목 없음)")}</b><small>${stamp(d.savedAt)}</small>
        </button>
        <button type="button" class="memo-draft-del" data-id="${d.id}" aria-label="삭제" title="삭제">×</button>
      </li>`).join("");
  }

  function loadInto(d) {
    title.value = d?.title || "";
    text.value = d?.body || "";
    st.title = title.value;
    st.body = text.value;
    st.draftId = d?.id || null;
    persist();
    renderDrafts();
  }

  $("#memoDraft").addEventListener("click", () => {
    if (!title.value.trim() && !text.value.trim()) return show("임시저장할 내용이 없습니다.", true);
    let d = findDraft(st.draftId);
    if (!d) {
      d = { id: Date.now().toString(36) + Math.random().toString(36).slice(2, 6) };
      st.draftId = d.id;
      persist();
    } else {
      drafts = drafts.filter((x) => x !== d);
    }
    Object.assign(d, { title: title.value, body: text.value, savedAt: Date.now() });
    drafts.unshift(d); // 최근 것이 위로
    saveDrafts();
    renderDrafts();
    show(`임시저장됨 · ${stamp(d.savedAt)}`);
  });

  draftList.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-id]");
    if (!btn) return;
    const d = findDraft(btn.dataset.id);
    if (!d) return;
    if (btn.classList.contains("memo-draft-del")) {
      if (!confirm(`'${d.title.trim() || "(제목 없음)"}' 임시저장본을 삭제할까요?`)) return;
      drafts = drafts.filter((x) => x !== d);
      saveDrafts();
      if (st.draftId === d.id) { st.draftId = null; persist(); }
      renderDrafts();
      return show("임시저장본을 삭제했습니다.");
    }
    if (d.id === st.draftId && !dirty()) return;
    if (dirty() && !confirm("작성 중인 내용이 임시저장되지 않았습니다. 버리고 불러올까요?")) return;
    loadInto(d);
    show(`불러옴 · ${stamp(d.savedAt)} 임시저장본`);
    text.focus();
  });

  $("#memoNew").addEventListener("click", () => {
    if (dirty() && !confirm("작성 중인 내용이 임시저장되지 않았습니다. 버리고 새로 쓸까요?")) return;
    loadInto(null);
    show("새 메모지");
    title.focus();
  });

  $("#memoForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!title.value.trim()) return show("제목을 입력해 주세요.", true), title.focus();
    if (!text.value.trim()) return show("본문을 입력해 주세요.", true), text.focus();
    saveBtn.disabled = true;
    saveBtn.textContent = "저장 중…";
    try {
      const res = await fetch("/api/memo", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: title.value, body: text.value, job_id: current?.id }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error);
      show(`저장됨 · writebetter/${data.name}`);
      // 정식 저장이 끝난 글의 임시저장본은 정리
      if (findDraft(st.draftId)) {
        drafts = drafts.filter((x) => x.id !== st.draftId);
        saveDrafts();
      }
      loadInto(null);
    } catch (err) {
      show(`저장 실패: ${err.message}`, true);
    } finally {
      saveBtn.disabled = false;
      saveBtn.textContent = "저장";
    }
  });

  renderDrafts();
  setCollapsed(!!st.collapsed);
})();

init();
