// M0 교무실 표시 시험(스탠바이미 내장 브라우저). PLAN 9.2의 확인 항목을 한 화면에서 기록한다.
// 구형 브라우저를 고려해 ES5 문법만 쓴다.
(function () {
  "use strict";
  var started = Date.now();
  var lastTick = Date.now();
  var lastEventAt = null;
  var maxGap = 0;
  var reconnects = 0;
  var sseFailures = 0;
  var mode = "sse";
  var es = null;
  var pollTimer = null;
  var lastAlertSeq = null;
  var alerts = 0;
  var beeps = 0;
  var freezes = [];
  var audioCtx = null;
  var soundUnlocked = false;
  var backoff = [1, 2, 4, 8, 16, 30];
  var attempt = 0;

  function $(id) { return document.getElementById(id); }
  function pad(n) { return (n < 10 ? "0" : "") + n; }
  function hms(d) { return pad(d.getHours()) + ":" + pad(d.getMinutes()) + ":" + pad(d.getSeconds()); }
  function log(msg) {
    var tr = document.createElement("tr");
    var a = document.createElement("td"); a.textContent = hms(new Date());
    var b = document.createElement("td"); b.textContent = msg;
    tr.appendChild(a); tr.appendChild(b);
    var t = $("log");
    t.insertBefore(tr, t.rows[1] || null);
    while (t.rows.length > 200) t.deleteRow(t.rows.length - 1);
  }
  function setConn(text, cls) { var c = $("conn"); c.textContent = text; c.className = "badge " + cls; }

  // ── 소리 ───────────────────────────────────────────
  function getCtx() {
    var AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    if (!audioCtx) audioCtx = new AC();
    return audioCtx;
  }
  function beep() {
    var ctx = getCtx();
    if (!ctx || ctx.state !== "running") return false;
    var o = ctx.createOscillator();
    var g = ctx.createGain();
    o.type = "sine";
    o.frequency.value = 880;
    g.gain.setValueAtTime(0.0001, ctx.currentTime);
    g.gain.exponentialRampToValueAtTime(0.4, ctx.currentTime + 0.02);
    g.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + 0.6);
    o.connect(g); g.connect(ctx.destination);
    o.start(); o.stop(ctx.currentTime + 0.65);
    beeps += 1;
    return true;
  }
  function tryAutoplay() {
    var ctx = getCtx();
    if (!ctx) { $("autoplay").textContent = "Web Audio 없음"; $("unlock").hidden = false; return; }
    var done = function () {
      if (ctx.state === "running") {
        soundUnlocked = true;
        $("autoplay").textContent = "가능";
        beep();
        log("자동 소리 가능");
      } else {
        $("autoplay").textContent = "차단됨(" + ctx.state + ")";
        $("unlock").hidden = false;
        log("자동 소리 차단: " + ctx.state);
      }
    };
    var p = ctx.resume ? ctx.resume() : null;
    if (p && p.then) {
      // resume이 사용자 조작을 기다리며 끝나지 않는 브라우저가 있어 1초 뒤에 판정한다.
      var settled = false;
      p.then(function () { if (!settled) { settled = true; done(); } }, function () { if (!settled) { settled = true; done(); } });
      setTimeout(function () { if (!settled) { settled = true; done(); } }, 1000);
    } else {
      setTimeout(done, 300);
    }
  }
  $("unlockbtn").addEventListener("click", function () {
    var ctx = getCtx();
    if (!ctx) return;
    var p = ctx.resume ? ctx.resume() : null;
    var after = function () {
      if (ctx.state === "running") {
        soundUnlocked = true;
        $("unlock").hidden = true;
        $("autoplay").textContent += " → 버튼 누른 뒤 가능";
        beep();
        log("버튼으로 소리 켬");
      } else {
        log("버튼 뒤에도 소리 안 됨: " + ctx.state);
      }
    };
    if (p && p.then) p.then(after, after); else setTimeout(after, 300);
  });

  // ── 시험 호출 ─────────────────────────────────────
  function onAlert(seq) {
    if (seq === lastAlertSeq) return;
    var first = lastAlertSeq === null && mode === "poll";
    lastAlertSeq = seq;
    if (first) return; // 폴링 시작 직후의 현재 값은 새 호출이 아니다
    alerts += 1;
    $("alertbox").hidden = false;
    setTimeout(function () { $("alertbox").hidden = true; }, 15000);
    var ok = beep();
    log("시험 호출 #" + seq + (ok ? " (알림음)" : " (소리 못 냄)"));
  }

  // ── SSE와 폴링 대체 ───────────────────────────────
  function markEvent() {
    var now = Date.now();
    if (lastEventAt !== null) maxGap = Math.max(maxGap, now - lastEventAt);
    lastEventAt = now;
  }
  function connect() {
    if (es) es.close();
    if (!window.EventSource) { startPolling("EventSource 없음"); return; }
    es = new EventSource("/stream");
    es.onopen = function () { attempt = 0; sseFailures = 0; setConn("연결됨(SSE)", "ok"); log("SSE 연결"); };
    es.addEventListener("tick", markEvent);
    es.addEventListener("alert", function (e) {
      markEvent();
      try { onAlert(JSON.parse(e.data).alert_seq); } catch (_) { /* 무시 */ }
    });
    es.onerror = function () {
      es.close();
      sseFailures += 1;
      reconnects += 1;
      setConn("연결 끊김", "bad");
      log("SSE 끊김 (" + sseFailures + "번째)");
      if (sseFailures >= 3) { startPolling("SSE 3회 연속 실패"); return; }
      var wait = backoff[Math.min(attempt, backoff.length - 1)];
      attempt += 1;
      setTimeout(connect, wait * 1000);
    };
  }
  function startPolling(reason) {
    if (mode === "poll") return;
    mode = "poll";
    lastAlertSeq = null;
    $("mode").textContent = "폴링(10초)";
    log("폴링으로 전환: " + reason);
    var poll = function () {
      var x = new XMLHttpRequest();
      x.open("GET", "/snapshot");
      x.timeout = 8000;
      x.onload = function () {
        if (x.status === 200) {
          markEvent();
          setConn("연결됨(폴링)", "ok");
          try { onAlert(JSON.parse(x.responseText).alert_seq); } catch (_) { /* 무시 */ }
        } else { setConn("연결 끊김", "bad"); }
      };
      x.onerror = x.ontimeout = function () { reconnects += 1; setConn("연결 끊김", "bad"); };
      x.send();
    };
    poll();
    pollTimer = setInterval(poll, 10000);
  }

  // ── 쿠키 유지 ─────────────────────────────────────
  function checkCookie() {
    var x = new XMLHttpRequest();
    x.open("GET", "/cookie");
    x.onload = function () {
      try {
        var d = JSON.parse(x.responseText);
        var t = new Date(d.first_seen * 1000);
        $("cookie").textContent = t.toLocaleString("ko-KR") + (d["new"] ? " (지금 처음 저장)" : " (유지됨)");
      } catch (_) { $("cookie").textContent = "확인 실패"; }
    };
    x.send();
  }

  // ── 시계와 멈춤 감지 ──────────────────────────────
  setInterval(function () {
    var now = Date.now();
    var gap = now - lastTick;
    if (gap > 5000) {
      freezes.push(Math.round(gap / 1000));
      log("화면이 " + Math.round(gap / 1000) + "초 동안 멈춰 있었음(절전·백그라운드 의심)");
    }
    lastTick = now;
    $("clock").textContent = hms(new Date());
    $("uptime").textContent = Math.floor((now - started) / 60000) + "분";
    $("beeps").textContent = beeps + "회";
    $("alerts").textContent = alerts + "회";
    $("reconnects").textContent = reconnects + "회";
    $("maxgap").textContent = maxGap ? (maxGap / 1000).toFixed(1) + "초" : "-";
    $("freezes").textContent = freezes.length ? freezes.length + "번, 최장 " + Math.max.apply(null, freezes) + "초" : "없음";
    if (mode === "sse" && lastEventAt !== null && now - lastEventAt > 45000) {
      log("45초 동안 이벤트 없음 → 재연결");
      lastEventAt = now;
      if (es) es.close();
      reconnects += 1;
      connect();
    }
  }, 1000);
  document.addEventListener("visibilitychange", function () {
    log(document.hidden ? "화면 숨김(hidden)" : "화면 다시 보임");
  });

  tryAutoplay();
  checkCookie();
  connect();
})();
