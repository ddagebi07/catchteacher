// M0 QR 시험. 읽은 문자열은 이 함수들 안에서만 쓰고 화면·저장소·네트워크로 내보내지 않는다.
// 형식을 해석하거나 암호를 풀지 않는다(CLAUDE.md). 길이, 문자 종류, 같은 값 여부만 본다.
(function () {
  "use strict";
  var video = document.getElementById("video");
  var canvas = document.createElement("canvas");
  var ctx = canvas.getContext("2d", { willReadFrequently: true });
  var stream = null;
  var scanning = false;
  var cameraStartedAt = 0;
  var firstDigest = null;
  var lastDigest = null;
  var lastAt = 0;
  var n = 0;

  function $(id) { return document.getElementById(id); }

  function classes(s) {
    var out = [];
    if (/[0-9]/.test(s)) out.push("숫자");
    if (/[a-z]/.test(s)) out.push("영소문자");
    if (/[A-Z]/.test(s)) out.push("영대문자");
    if (/[^0-9A-Za-z]/.test(s)) out.push("기호·기타");
    return out.join(", ");
  }

  async function digest(s) {
    if (!(window.crypto && crypto.subtle)) return null; // 보안 컨텍스트가 아니면 없음
    var buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
    return Array.from(new Uint8Array(buf)).map(function (b) { return b.toString(16).padStart(2, "0"); }).join("");
  }

  async function analyze(value, method, elapsedMs) {
    var d = await digest(value);
    // 같은 값을 연속으로 계속 읽는 것은 1건으로 본다(3초 안).
    var now = Date.now();
    if (d && d === lastDigest && now - lastAt < 3000) return;
    lastDigest = d; lastAt = now;
    if (firstDigest === null) firstDigest = d;
    n += 1;
    var sid = $("sid").value;
    var hasSid = /^\d{5}$/.test(sid) ? (value.indexOf(sid) >= 0 ? "예" : "아니요") : "-";
    var cells = [
      String(n), method, new Date().toLocaleTimeString("ko-KR"), String(value.length),
      classes(value), value.indexOf("://") >= 0 ? "예" : "아니요", hasSid,
      d === null ? "확인 불가" : (n === 1 ? "-" : (d === firstDigest ? "같음" : "다름")),
      d === null ? "-" : d.slice(0, 4), elapsedMs === null ? "-" : (elapsedMs / 1000).toFixed(1) + "초",
    ];
    value = null; // 더 이상 참조하지 않는다
    var tr = document.createElement("tr");
    cells.forEach(function (c) { var td = document.createElement("td"); td.textContent = c; tr.appendChild(td); });
    $("results").appendChild(tr);
  }

  function tick() {
    if (!scanning) return;
    if (video.readyState === video.HAVE_ENOUGH_DATA) {
      // 처리량을 줄이려고 가로 640px로 줄여 읽는다.
      var scale = Math.min(1, 640 / video.videoWidth);
      canvas.width = Math.round(video.videoWidth * scale);
      canvas.height = Math.round(video.videoHeight * scale);
      ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
      var img = ctx.getImageData(0, 0, canvas.width, canvas.height);
      // 휴대폰 화면의 QR은 반전이 아닐 가능성이 높지만, 반사 시험을 위해 둘 다 시도한다.
      var code = window.jsQR(img.data, img.width, img.height, { inversionAttempts: "attemptBoth" });
      if (code && code.data) {
        analyze(code.data, "카메라", Date.now() - cameraStartedAt);
        cameraStartedAt = Date.now();
      }
    }
    setTimeout(function () { requestAnimationFrame(tick); }, 150);
  }

  async function listCameras() {
    if (!navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) return;
    var devices = await navigator.mediaDevices.enumerateDevices();
    var sel = $("camera");
    devices.filter(function (d) { return d.kind === "videoinput"; }).forEach(function (d, i) {
      if (Array.prototype.some.call(sel.options, function (o) { return o.value === d.deviceId; })) return;
      var o = document.createElement("option");
      o.value = d.deviceId;
      o.textContent = d.label || ("카메라 " + (i + 1));
      sel.appendChild(o);
    });
  }

  async function start() {
    stop();
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      $("caminfo").textContent = "이 브라우저에서 카메라를 쓸 수 없습니다(보안 컨텍스트가 아니거나 WebView 권한 없음).";
      $("caminfo").className = "bad";
      return;
    }
    var id = $("camera").value;
    var constraints = { audio: false, video: id ? { deviceId: { exact: id } } : { facingMode: "user" } };
    try {
      stream = await navigator.mediaDevices.getUserMedia(constraints);
    } catch (e) {
      $("caminfo").textContent = "카메라 열기 실패: " + e.name;
      $("caminfo").className = "bad";
      return;
    }
    video.srcObject = stream;
    await video.play();
    var s = stream.getVideoTracks()[0].getSettings();
    $("caminfo").textContent = "카메라 켜짐: " + (s.width || "?") + "×" + (s.height || "?") + ", " + (s.frameRate ? Math.round(s.frameRate) + "fps" : "");
    $("caminfo").className = "muted";
    scanning = true;
    cameraStartedAt = Date.now();
    listCameras();
    tick();
  }

  function stop() {
    scanning = false;
    if (stream) stream.getTracks().forEach(function (t) { t.stop(); });
    stream = null;
    video.srcObject = null;
    $("caminfo").textContent = "카메라 꺼짐";
  }

  $("start").addEventListener("click", start);
  $("stop").addEventListener("click", stop);
  $("scanner").addEventListener("keydown", function (e) {
    if (e.key === "Enter") {
      e.preventDefault();
      var v = e.target.value;
      e.target.value = "";
      if (v) analyze(v, "스캐너", null);
    }
  });
  $("clear").addEventListener("click", function () {
    var t = $("results");
    while (t.rows.length > 1) t.deleteRow(1);
    firstDigest = null; lastDigest = null; n = 0;
  });
  window.addEventListener("pagehide", stop);
  listCameras();
})();
