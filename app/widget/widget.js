/*
 * Store support chat widget. Optional: a site can call the API directly instead.
 * <script src="https://BOT_HOST/widget.js" data-api="https://BOT_HOST" data-tenant="umerstore"
 *         data-key="PUBLIC_KEY" data-title="Umer Store Help" defer></script>
 */
(function () {
  var s = document.currentScript;
  if (!s) return;
  var API = (s.dataset.api || "").replace(/\/$/, "");
  var TENANT = s.dataset.tenant;
  var KEY = s.dataset.key || "";
  var TITLE = s.dataset.title || "Help";
  var COLOR = s.dataset.color || "#16a34a";
  var convKey = "ssb_conv_" + TENANT;

  var css = "#ssb-btn{position:fixed;right:18px;bottom:18px;z-index:99999;border:0;border-radius:28px;padding:12px 18px;background:" + COLOR + ";color:#fff;font:600 15px system-ui;box-shadow:0 4px 14px rgba(0,0,0,.2);cursor:pointer}" +
    "#ssb-box{position:fixed;right:18px;bottom:76px;z-index:99999;width:340px;max-width:calc(100vw - 24px);height:480px;max-height:calc(100vh - 110px);background:#fff;border-radius:14px;box-shadow:0 8px 30px rgba(0,0,0,.25);display:none;flex-direction:column;overflow:hidden;font:14px system-ui}" +
    "#ssb-box header{background:" + COLOR + ";color:#fff;padding:12px 14px;font-weight:600}" +
    "#ssb-log{flex:1;overflow:auto;padding:10px;background:#f7f7f8}" +
    ".ssb-m{margin:6px 0;padding:8px 11px;border-radius:12px;max-width:85%;white-space:pre-wrap;line-height:1.6}" +
    ".ssb-u{background:" + COLOR + ";color:#fff;margin-left:auto}" +
    ".ssb-b{background:#fff;border:1px solid #e5e7eb;font-family:'Noto Nastaliq Urdu','Jameel Noori Nastaleeq',system-ui}" +
    ".ssb-wa{display:inline-block;margin-top:6px;padding:6px 10px;background:#25d366;color:#fff;border-radius:8px;text-decoration:none}" +
    "#ssb-form{display:flex;border-top:1px solid #e5e7eb}#ssb-in{flex:1;border:0;padding:12px;font:14px system-ui;outline:none}" +
    "#ssb-send{border:0;background:none;color:" + COLOR + ";font-weight:700;padding:0 14px;cursor:pointer}";
  var st = document.createElement("style");
  st.textContent = css;
  document.head.appendChild(st);

  var btn = document.createElement("button");
  btn.id = "ssb-btn";
  btn.textContent = TITLE;
  var box = document.createElement("div");
  box.id = "ssb-box";
  box.innerHTML = '<header></header><div id="ssb-log"></div><form id="ssb-form"><input id="ssb-in" maxlength="1000" autocomplete="off" placeholder="Ask in English or Urdu..."><button id="ssb-send">Send</button></form>';
  box.querySelector("header").textContent = TITLE;
  document.body.appendChild(btn);
  document.body.appendChild(box);
  var log = box.querySelector("#ssb-log");
  var input = box.querySelector("#ssb-in");

  function add(text, who, extra) {
    var d = document.createElement("div");
    d.className = "ssb-m " + (who === "u" ? "ssb-u" : "ssb-b");
    d.textContent = text;
    if (who === "b" && /[؀-ۿ]/.test(text)) d.dir = "rtl";
    if (extra && extra.whatsapp) {
      var a = document.createElement("a");
      a.className = "ssb-wa";
      a.href = extra.whatsapp;
      a.target = "_blank";
      a.rel = "noopener";
      a.textContent = "WhatsApp";
      d.appendChild(document.createElement("br"));
      d.appendChild(a);
    }
    log.appendChild(d);
    log.scrollTop = log.scrollHeight;
    return d;
  }

  btn.onclick = function () {
    var open = box.style.display === "flex";
    box.style.display = open ? "none" : "flex";
    if (!open && !log.childElementCount) add("السلام علیکم! میں آپ کی کیا مدد کر سکتا ہوں؟", "b");
    if (!open) input.focus();
  };

  box.querySelector("#ssb-form").onsubmit = function (e) {
    e.preventDefault();
    var text = input.value.trim();
    if (!text) return;
    input.value = "";
    add(text, "u");
    var wait = add("...", "b");
    fetch(API + "/v1/" + encodeURIComponent(TENANT) + "/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Bot-Key": KEY },
      body: JSON.stringify({ message: text, conversation_id: localStorage.getItem(convKey), page_url: location.pathname })
    })
      .then(function (r) { return r.json(); })
      .then(function (j) {
        wait.remove();
        if (j.conversation_id) localStorage.setItem(convKey, j.conversation_id);
        add(j.reply || "Sorry, please try again.", "b", { whatsapp: j.handoff && j.handoff.whatsapp_url });
      })
      .catch(function () {
        wait.remove();
        add("Sorry, the chat is not available right now.", "b");
      });
  };
})();
