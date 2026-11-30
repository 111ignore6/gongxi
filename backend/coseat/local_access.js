"use strict";
const $ = id => document.getElementById(id);
let busy = false;
function show(id, visible) { $(id).hidden = !visible; }
function status(text) { $("status").textContent = text; }
async function api(path, method = "GET") {
    const response = await fetch("/api/v2" + path, {method, credentials: "same-origin", cache: "no-store"});
    return {status: response.status, data: await response.json()};
}
async function refresh() {
    show("pairing", false); show("claim", false);
    const r = await api("/me");
    if (r.status === 200) {
        status("已恢复身份：" + r.data.principal.display_name);
        show("logout", true); show("pair", false);
    } else if (r.status === 401) {
        status("首次绑定或会话已过期。");
        show("logout", false); show("pair", true);
    } else { status("无法恢复身份，请检查本机服务。"); }
}
function action(id, run) {
    $(id).addEventListener("click", async () => {
        if (busy) return;
        busy = true; $(id).disabled = true;
        try { await run(); }
        catch { status("本机服务暂不可用，请重试。"); }
        finally { busy = false; $(id).disabled = false; }
    });
}
action("pair", async () => {
    const r = await api("/local/pair", "POST");
    if (r.status !== 200) { status(r.data.error?.message || "配对失败"); return; }
    $("code").textContent = r.data.code;
    $("command").textContent = "python scripts/coseat_local.py approve " + r.data.code;
    status("等待本机确认（5 分钟内有效）");
    show("pairing", true); show("claim", true);
});
action("claim", async () => {
    const r = await api("/local/claim", "POST");
    if (r.status === 200) { await refresh(); return; }
    if (r.status === 202) { status("尚未批准，请先在本机终端确认。"); return; }
    status(r.data.error?.message || "配对失效，请重新绑定。");
    show("pairing", false); show("claim", false); show("pair", true);
});
action("logout", async () => { const r = await api("/local/logout", "POST"); if (r.status === 200) await refresh(); else status("退出失败，请重试。"); });
refresh().catch(() => status("无法连接本机服务，请检查服务状态。"));
