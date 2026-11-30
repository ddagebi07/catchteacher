// M0 SSE 시험. 본 시스템과 같은 기준: 45초 동안 아무것도 없으면 재연결, 간격 1,2,4,8,16,30초.
(function () {
  "use strict";
  var started = Date.now();
  var lastEventAt = null;
  var count = 0;
  var reconnects = 0;
  var maxGap = 0;
  var es = null;
  var backoff = [1, 2, 4, 8, 16, 30];
  var attempt = 0;
  var watchdog = null;

  function $(id) { return document.getElementById(id); }
  function log(msg) {
    var tr = document.createElement("tr");
    var t = new Date().toLocaleTimeString("ko-KR");
    tr.innerHTML = "<td></td><td></td>";
    tr.children[0].textContent = t;
    tr.children[1].textContent = msg;
    var table = $("log");
    table.insertBefore(tr, table.children[1] || null);
  }
  function setState(text, cls) { var s = $("state"); s.textContent = text; s.className = "badge " + cls; }

  function connect() {
    if (es) es.close();
    es = new EventSource("/stream");
    es.onopen = function () { attempt = 0; setState("연결됨", "ok"); log("연결됨"); };
    es.addEventListener("tick", function (e) {
      var now = Date.now();
      if (lastEventAt !== null) maxGap = Math.max(maxGap, now - lastEventAt);
      lastEventAt = now;
      count += 1;
      try {
        var d = JSON.parse(e.data);
        $("lag").textContent = (now - Date.parse(d.server)) + "ms";
      } catch (_) { /* 무시 */ }
    });
    es.onerror = function () {
      setState("연결 끊김", "bad");
      log("오류 또는 끊김");
      es.close();
      scheduleReconnect();
    };
  }
  function scheduleReconnect() {
    var wait = backoff[Math.min(attempt, backoff.length - 1)];
    attempt += 1;
    reconnects += 1;
    log(wait + "초 뒤 재연결");
    setTimeout(connect, wait * 1000);
  }
  watchdog = setInterval(function () {
    var now = Date.now();
    $("elapsed").textContent = Math.round((now - started) / 1000) + "초";
    $("count").textContent = String(count);
    $("reconnects").textContent = String(reconnects);
    $("maxgap").textContent = maxGap ? (maxGap / 1000).toFixed(1) + "초" : "-";
    if (lastEventAt !== null && now - lastEventAt > 45000 && es && es.readyState !== 2) {
      log("45초 동안 이벤트 없음 → 재연결");
      lastEventAt = now;
      es.close();
      scheduleReconnect();
    }
  }, 1000);
  connect();
})();
