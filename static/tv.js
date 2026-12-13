// TV 브라우저(삼성 Tizen, LG webOS)는 오래된 엔진인 경우가 있어 ?. ?? 같은 최신 문법은 쓰지 않는다.
(function () {
  var CAT_OF = {
    article: "기사원문", google_news: "구글뉴스", naver_news: "네이버", naver_blog: "네이버", naver_cafe: "네이버",
    naver_web: "네이버", youtube: "유튜브", comment: "댓글", threads: "쓰레드", instagram: "인스타그램"
  };
  var lastTs = null;
  var main = document.getElementById("main");
  var live = document.getElementById("live");

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function getJSON(url, cb) {
    var x = new XMLHttpRequest();
    x.open("GET", url);
    x.timeout = 8000;
    x.onload = function () { cb(x.status === 200 ? JSON.parse(x.responseText) : null); };
    x.onerror = x.ontimeout = function () { cb(null); };
    x.send();
  }
  function list(items, tag) {
    if (!items || !items.length) return "";
    return "<" + tag + ">" + items.map(function (f) { return "<li>" + esc(f) + "</li>"; }).join("") + "</" + tag + ">";
  }

  function render(job) {
    var r = job.result;
    var rows = r ? r.rows : (job.sources || []).map(function (s) {
      return { category: CAT_OF[s.source] || "웹검색", title: s.title, press: s.press, date: s.date, summary: (s.content || "").slice(0, 200) };
    });
    var html = '<p class="kicker">BRIEF · ' + esc(job.topic) + "</p>";
    html += "<h1>" + esc(r ? r.headline : job.topic) + "</h1>";
    if (r && r.overview) html += '<p class="overview">' + esc(r.overview) + "</p>";

    if (r && r.conflicts && r.conflicts.length) {
      html += "<h2>출처마다 엇갈리는 사실</h2>";
      html += r.conflicts.map(function (c) {
        return '<div class="conflict"><h3>' + esc(c.topic) + "</h3>" +
          (c.versions || []).map(function (v) {
            var by = (v.sources || []).map(function (s) { return s.id; }).join(", ");
            return '<div class="version">' + esc(v.claim) + (by ? ' <span class="meta">' + esc(by) + "</span>" : "") + "</div>";
          }).join("") +
          (c.note ? '<p class="note">' + esc(c.note) + "</p>" : "") + "</div>";
      }).join("");
    }

    html += "<h2>출처별 사실</h2>";
    html += rows.map(function (x) {
      var meta = [x.press, x.date].filter(Boolean).join(" · ");
      return '<div class="row"><span class="tag">' + esc(x.category) + '</span><div class="main">' +
        '<p class="title">' + esc(x.title) + "</p>" + (meta ? '<span class="meta">' + esc(meta) + "</span>" : "") +
        (x.unique_facts && x.unique_facts.length ? list(x.unique_facts, "ul") : (x.summary ? '<p class="summary">' + esc(x.summary) + "</p>" : "")) +
        (x.differs ? '<p class="differs">' + esc(x.differs) + "</p>" : "") + "</div></div>";
    }).join("");

    if (r && r.common_facts && r.common_facts.length) html += "<h2>공통으로 확인된 사실</h2>" + list(r.common_facts, "ul");
    if (r && r.angles && r.angles.length) html += "<h2>글쓰기 각도</h2>" + list(r.angles, "ol");
    main.innerHTML = html;
    window.scrollTo(0, 0);
  }

  function tick() {
    getJSON("/api/tv/state", function (st) {
      if (!st) {
        live.textContent = "노트북 연결 끊김 — 재시도 중";
        live.className = "live err";
        return;
      }
      live.className = "live";
      live.textContent = "● 연결됨";
      if (st.job_id && st.ts !== lastTs) {
        getJSON("/api/research/" + st.job_id, function (job) {
          if (job) { lastTs = st.ts; render(job); }
        });
      }
    });
  }
  tick();
  setInterval(tick, 3000);

  // 리모컨 방향키로 스크롤 (일부 TV 브라우저는 기본 스크롤이 커서 이동이라 직접 처리)
  document.addEventListener("keydown", function (e) {
    var k = e.key || e.keyCode;
    var step = window.innerHeight * 0.6;
    if (k === "ArrowDown" || k === 40 || k === "PageDown" || k === 34) { window.scrollBy(0, step); e.preventDefault(); }
    if (k === "ArrowUp" || k === 38 || k === "PageUp" || k === 33) { window.scrollBy(0, -step); e.preventDefault(); }
  });
})();
