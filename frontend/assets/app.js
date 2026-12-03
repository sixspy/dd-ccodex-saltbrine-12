/**
 * 盐田晒卤结晶台 — 前端共用脚本（Vue3 CDN + 原生 DOM）
 */
(function () {
  const TOKEN_KEY = "saltbrine_session_token";
  const USER_KEY = "saltbrine_session_user";

  function getToken() {
    return localStorage.getItem(TOKEN_KEY) || "";
  }

  function setSession(token, profile) {
    localStorage.setItem(TOKEN_KEY, token);
    localStorage.setItem(USER_KEY, JSON.stringify(profile || {}));
  }

  function clearSession() {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(USER_KEY);
  }

  function getUser() {
    try {
      return JSON.parse(localStorage.getItem(USER_KEY) || "{}");
    } catch (_e) {
      return {};
    }
  }

  async function api(path, options) {
    const opts = Object.assign({ headers: {} }, options || {});
    const token = getToken();
    if (token) {
      opts.headers["X-Saltbrine-Token"] = token;
    }
    if (opts.body && typeof opts.body === "object" && !(opts.body instanceof FormData)) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(opts.body);
    }
    const res = await fetch(path, opts);
    let data = null;
    const ct = res.headers.get("content-type") || "";
    if (ct.includes("application/json")) {
      data = await res.json();
    } else {
      data = { raw: await res.text() };
    }
    if (!res.ok) {
      const msg =
        (data && data.detail && (data.detail.message || data.detail)) ||
        (data && data.message) ||
        "请求失败";
      const err = new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
      err.status = res.status;
      err.payload = data;
      throw err;
    }
    return data;
  }

  function requireAuth(redirectLogin) {
    if (!getToken()) {
      if (redirectLogin !== false) {
        window.location.href = "/login";
      }
      return false;
    }
    return true;
  }

  function mountTopbar(active) {
    const el = document.getElementById("sb-topbar-mount");
    if (!el) return;
    const user = getUser();
    const links = [
      { href: "/index", label: "总览", key: "index" },
      { href: "/ponds", label: "纳潮池账", key: "ponds" },
      { href: "/evaporate", label: "蒸发卤度", key: "evaporate" },
      { href: "/seal", label: "卤度封存", key: "seal" },
      { href: "/crystal", label: "结晶分级", key: "crystal" },
      { href: "/mounds", label: "堆坨入库", key: "mounds" },
      { href: "/ship", label: "发运扣坨", key: "ship" },
      { href: "/stubs", label: "外置空桩", key: "stubs" },
    ];
    const nav = links
      .map(function (l) {
        const cls = l.key === active ? "sb-active" : "";
        return '<a class="' + cls + '" href="' + l.href + '">' + l.label + "</a>";
      })
      .join("");
    el.innerHTML =
      '<header class="sb-topbar">' +
      '<span class="sb-brand">盐田晒卤结晶台</span>' +
      '<nav class="sb-nav">' +
      nav +
      "</nav>" +
      '<div class="sb-user">' +
      (user.display_name || user.username || "未命名") +
      " · " +
      (user.role === "writer" ? "写权限" : "只读") +
      '<br><button type="button" class="sb-btn sb-btn-secondary" id="sb-logout-btn" style="margin-top:4px;padding:2px 8px;font-size:12px">退出</button>' +
      "</div>" +
      "</header>";
    const logout = document.getElementById("sb-logout-btn");
    if (logout) {
      logout.addEventListener("click", async function () {
        try {
          await api("/api/auth/logout", { method: "POST" });
        } catch (_e) {
          /* 忽略 */
        }
        clearSession();
        window.location.href = "/login";
      });
    }
  }

  function showAlert(containerId, message, isError) {
    const box = document.getElementById(containerId);
    if (!box) return;
    box.className = "sb-alert " + (isError ? "sb-alert-error" : "sb-alert-ok");
    box.textContent = message;
    box.classList.remove("sb-hidden");
  }

  function formatTon(v) {
    const n = Number(v);
    if (Number.isNaN(n)) return "—";
    return n.toFixed(2) + " 吨";
  }

  function renderTable(tbodyId, rows, columns) {
    const tb = document.getElementById(tbodyId);
    if (!tb) return;
    if (!rows || !rows.length) {
      tb.innerHTML = '<tr><td colspan="' + columns.length + '">暂无数据</td></tr>';
      return;
    }
    tb.innerHTML = rows
      .map(function (row) {
        const tds = columns
          .map(function (col) {
            let val = row[col.key];
            if (col.format) val = col.format(val, row);
            return "<td>" + (val == null ? "—" : val) + "</td>";
          })
          .join("");
        return "<tr>" + tds + "</tr>";
      })
      .join("");
  }

  async function pageIndex() {
    requireAuth();
    mountTopbar("index");
    const data = await api("/api/dashboard/summary");
    const meta = await api("/api/meta");
    document.getElementById("sb-meta-name").textContent = meta.name;
    document.getElementById("sb-meta-chain").textContent = meta.main_chain;
    document.getElementById("sb-stat-ponds").textContent = (data.ponds || []).length;
    document.getElementById("sb-stat-unsealed").textContent = data.unsealed_evap_count || 0;
    document.getElementById("sb-stat-yards").textContent = (data.yards || []).length;
    document.getElementById("sb-stat-ships").textContent = (data.recent_shipments || []).length;
    renderTable("sb-ship-tbody", data.recent_shipments, [
      { key: "ship_code" },
      { key: "consignee" },
      { key: "ship_ton", format: formatTon },
      { key: "shipped_at" },
    ]);
  }

  async function pageLogin() {
    const form = document.getElementById("sb-login-form");
    if (!form) return;
    form.addEventListener("submit", async function (ev) {
      ev.preventDefault();
      const fd = new FormData(form);
      try {
        const res = await api("/api/auth/login", {
          method: "POST",
          body: {
            username: fd.get("username"),
            password: fd.get("password"),
          },
        });
        setSession(res.token, {
          username: res.username,
          role: res.role,
          display_name: res.display_name,
        });
        window.location.href = "/index";
      } catch (err) {
        showAlert("sb-login-alert", err.message || "登录失败", true);
      }
    });
  }

  async function pagePonds() {
    requireAuth();
    mountTopbar("ponds");
    const list = await api("/api/tide/ledgers");
    renderTable("sb-tide-tbody", list.items, [
      { key: "pond_code" },
      { key: "tide_date" },
      { key: "inflow_cubic" },
      { key: "salinity_start" },
      { key: "salinity_end" },
      { key: "recorder" },
      { key: "note", format: function (v) { return v || ""; } },
    ]);
    const user = getUser();
  const form = document.getElementById("sb-tide-form");
    if (form && user.role === "writer") {
      form.classList.remove("sb-hidden");
      form.addEventListener("submit", async function (ev) {
        ev.preventDefault();
        const fd = new FormData(form);
        try {
          await api("/api/tide/ledgers", {
            method: "POST",
            body: {
              pond_code: fd.get("pond_code"),
              tide_date: fd.get("tide_date"),
              inflow_cubic: parseFloat(fd.get("inflow_cubic")),
              salinity_start: parseFloat(fd.get("salinity_start")),
              salinity_end: parseFloat(fd.get("salinity_end")),
              note: fd.get("note") || "",
            },
          });
          showAlert("sb-ponds-alert", "纳潮账已登记", false);
          pagePonds();
        } catch (err) {
          showAlert("sb-ponds-alert", err.message, true);
        }
      });
    }
    sb12PondsInit();
  }

  async function pageEvaporate() {
    requireAuth();
    mountTopbar("evaporate");
    const list = await api("/api/evap/readings");
    renderTable("sb-evap-tbody", list.items, [
      { key: "pool_code" },
      { key: "sampled_at" },
      { key: "brix_value" },
      { key: "refract_source" },
      { key: "operator_name" },
    ]);
    const form = document.getElementById("sb-evap-form");
    const user = getUser();
    if (form && user.role === "writer") {
      form.addEventListener("submit", async function (ev) {
        ev.preventDefault();
        const fd = new FormData(form);
        try {
          await api("/api/evap/readings/manual", {
            method: "POST",
            body: {
              pool_code: fd.get("pool_code"),
              brix_value: parseFloat(fd.get("brix_value")),
              surface_temp_c: parseFloat(fd.get("surface_temp_c")),
              tide_ledger_id: fd.get("tide_ledger_id")
                ? parseInt(fd.get("tide_ledger_id"), 10)
                : null,
            },
          });
          showAlert("sb-evap-alert", "卤度采集已保存", false);
          pageEvaporate();
        } catch (err) {
          showAlert("sb-evap-alert", err.message, true);
        }
      });
    }
    sb12EvaporateInit();
  }

  async function pageSeal() {
    requireAuth();
    mountTopbar("seal");
    const sealed = await api("/api/seal/list");
    renderTable("sb-seal-tbody", sealed.items, [
      { key: "id" },
      { key: "seal_code" },
      { key: "pool_code" },
      { key: "sealed_brix" },
      { key: "witness" },
      { key: "status" },
    ]);
    const unsealed = await api("/api/evap/unsealed");
    const tb = document.getElementById("sb-unsealed-tbody");
    const user = getUser();
    if (tb) {
      if (!unsealed.items || !unsealed.items.length) {
        tb.innerHTML = '<tr><td colspan="5">全部采集已封存</td></tr>';
      } else {
        tb.innerHTML = unsealed.items
          .map(function (row) {
            const btn =
              user.role === "writer"
                ? '<button type="button" class="sb-btn" data-seal-id="' +
                  row.id +
                  '">封存快照</button>'
                : "—";
            return (
              "<tr><td>" +
              row.id +
              "</td><td>" +
              row.pool_code +
              "</td><td>" +
              row.brix_value +
              "</td><td>" +
              row.sampled_at +
              "</td><td>" +
              btn +
              "</td></tr>"
            );
          })
          .join("");
      }
      tb.querySelectorAll("[data-seal-id]").forEach(function (btn) {
        btn.addEventListener("click", async function () {
          const id = parseInt(btn.getAttribute("data-seal-id"), 10);
          try {
            await api("/api/seal/create", {
              method: "POST",
              body: { evap_reading_id: id, witness: "" },
            });
            showAlert("sb-seal-alert", "快照已封存", false);
            pageSeal();
          } catch (err) {
            showAlert("sb-seal-alert", err.message, true);
          }
        });
      });
    }
    sb12SealInit();
  }

  async function pageCrystal() {
    requireAuth();
    mountTopbar("crystal");
    const certs = await api("/api/crystal/certs?include_voided=true");
    renderTable("sb-cert-tbody", certs.items, [
      { key: "cert_code" },
      { key: "snapshot_pond", format: function (v) { return v || "—"; } },
      { key: "seal_code" },
      { key: "grade_class" },
      { key: "net_ton", format: formatTon },
      {
        key: "voided",
        format: function (v, row) {
          if (v) return '<span class="sb-badge sb-badge-black">已作废·整号拉黑</span>';
          return row.qualified
            ? '<span class="sb-badge sb-badge-ok">合格</span>'
            : '<span class="sb-badge sb-badge-warn">不合格</span>';
        },
      },
      {
        key: "id",
        format: function (_v, row) {
          return '<button type="button" class="sb-btn sb-btn-danger sb-btn-mini" ' +
            'data-sb-blacklist-cert="' + sb12Escape(row.cert_code) + '">作废拉黑</button>';
        },
      },
    ]);
    const form = document.getElementById("sb-grade-form");
    const user = getUser();
    if (form && user.role === "writer" && !form.dataset.sbBound) {
      form.dataset.sbBound = "1";
      form.addEventListener("submit", async function (ev) {
        ev.preventDefault();
        const fd = new FormData(form);
        try {
          await api("/api/crystal/issue", {
            method: "POST",
            body: {
              brine_seal_id: parseInt(fd.get("brine_seal_id"), 10),
              grade_class: fd.get("grade_class"),
              net_ton: parseFloat(fd.get("net_ton")),
              moisture_pct: parseFloat(fd.get("moisture_pct")),
            },
          });
          showAlert("sb-crystal-alert", "正式分级证已签发", false);
          pageCrystal();
        } catch (err) {
          showAlert("sb-crystal-alert", err.message, true);
        }
      });
    }
    sb12CrystalInit();
  }

  async function pageMounds() {
    requireAuth();
    mountTopbar("mounds");
    const mounds = await api("/api/mound/list");
    renderTable("sb-mound-tbody", mounds.items, [
      { key: "mound_code" },
      { key: "yard_slot" },
      { key: "cert_code" },
      { key: "stacked_ton", format: formatTon },
      { key: "remain_ton", format: formatTon },
    ]);
    const form = document.getElementById("sb-mound-form");
    const user = getUser();
    if (form && user.role === "writer") {
      form.addEventListener("submit", async function (ev) {
        ev.preventDefault();
        const fd = new FormData(form);
        try {
          await api("/api/mound/stack", {
            method: "POST",
            body: {
              grade_cert_id: parseInt(fd.get("grade_cert_id"), 10),
              yard_slot: fd.get("yard_slot"),
              stacked_ton: parseFloat(fd.get("stacked_ton")),
            },
          });
          showAlert("sb-mound-alert", "堆坨入库完成", false);
          pageMounds();
        } catch (err) {
          showAlert("sb-mound-alert", err.message, true);
        }
      });
    }
    sb12MoundsInit();
  }

  async function pageShip() {
    requireAuth();
    mountTopbar("ship");
    const ships = await api("/api/ship/list");
    renderTable("sb-ship-tbody", ships.items, [
      { key: "ship_code" },
      { key: "mound_code" },
      { key: "ship_ton", format: formatTon },
      { key: "consignee" },
      { key: "shipped_at" },
    ]);
    const form = document.getElementById("sb-ship-form");
    const user = getUser();
    if (form && user.role === "writer") {
      form.addEventListener("submit", async function (ev) {
        ev.preventDefault();
        const fd = new FormData(form);
        try {
          await api("/api/ship/dispatch", {
            method: "POST",
            body: {
              mound_id: parseInt(fd.get("mound_id"), 10),
              ship_ton: parseFloat(fd.get("ship_ton")),
              consignee: fd.get("consignee"),
            },
          });
          showAlert("sb-ship-alert", "发运扣坨已记账", false);
          pageShip();
        } catch (err) {
          showAlert("sb-ship-alert", err.message, true);
        }
      });
    }
  }

  async function pageStubs() {
    requireAuth();
    mountTopbar("stubs");
    async function refresh() {
      const r = await api("/api/stubs/refract/status");
      const h = await api("/api/stubs/humidity/status");
      document.getElementById("sb-refract-status").textContent = JSON.stringify(r, null, 2);
      document.getElementById("sb-humidity-status").textContent = JSON.stringify(h, null, 2);
    }
    await refresh();
    const user = getUser();
    if (user.role === "writer") {
      document.getElementById("sb-stub-actions").classList.remove("sb-hidden");
    }
    document.getElementById("sb-refract-connect").addEventListener("click", async function () {
      const cable = document.getElementById("sb-cable-id").value;
      await api("/api/stubs/refract/connect", { method: "POST", body: { cable_id: cable } });
      await refresh();
    });
    document.getElementById("sb-humidity-pair").addEventListener("click", async function () {
      const sn = document.getElementById("sb-sensor-sn").value;
      await api("/api/stubs/humidity/pair", { method: "POST", body: { sensor_sn: sn } });
      await refresh();
    });
  }

  // ======================================================================
  // saltbrine-12：跨池卤度快照误绑联防（甲写法 UI 契约）
  // 红/绿唯一依据是服务端返回的 match + status；前端不得把错池绑证渲染成齐套绿。
  // ======================================================================
  let sb12TickTimer = null;

  function sb12Escape(v) {
    return String(v == null ? "" : v).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
    });
  }

  function sb12FmtRemain(seconds) {
    const s = Math.max(0, parseInt(seconds, 10) || 0);
    const m = Math.floor(s / 60);
    const r = s % 60;
    return (m < 10 ? "0" + m : "" + m) + ":" + (r < 10 ? "0" + r : "" + r);
  }

  async function sb12LoadStatus() {
    try {
      return await api("/api/sb12/ops/status");
    } catch (_e) {
      return null;
    }
  }

  function sb12RenderPlateBanner(mountId, st) {
    const el = document.getElementById(mountId);
    if (!el) return;
    if (!st || !st.plate) {
      el.className = "sb-plate-banner sb-hidden";
      el.innerHTML = "";
      return;
    }
    const p = st.plate;
    const ponds = Array.isArray(p.pond_codes) ? p.pond_codes.join("、") : (p.pond_codes || "");
    const hung = p.status === "hung";
    const signCount = st.acceptance ? st.acceptance.sign_count : 0;
    el.className = "sb-plate-banner " + (hung ? "sb-plate-locked" : "sb-plate-open");
    el.setAttribute("data-sb-plate-no", p.plate_no || "");
    el.setAttribute("data-sb-plate-ponds", ponds);
    el.innerHTML =
      '<span class="sb-plate-medal">铜牌</span>' +
      '<div class="sb-plate-text">' +
      "<strong>绑证停工铜牌 " + sb12Escape(p.plate_no) + "</strong>" +
      "（编号与池号同窗对读：" + sb12Escape(ponds) + "）" +
      '<span class="sb-plate-state">' +
      (hung ? "● 悬挂停工 · 渡板未钉平/验收缺签 · 双池写口灰态" : "● 已摘除 · 双池写口放行") +
      "</span>" +
      (st.acceptance
        ? "；渡板钉平验收单 " + sb12Escape(st.acceptance.accept_no) + " 双签 " + signCount + "/2"
        : "") +
      "</div>";
    el.classList.remove("sb-hidden");
  }

  function sb12GateWriteControls(st) {
    const locked = !!(st && st.any_write_locked);
    ["sb-issue-btn", "sb-bind-issue-btn"].forEach(function (id) {
      const b = document.getElementById(id);
      if (b) {
        b.disabled = locked; // 铜牌摘除前签发钮保持灰
        b.classList.toggle("sb-btn-disabled", locked);
      }
    });
    const tideForm = document.getElementById("sb-tide-form");
    if (tideForm) {
      tideForm.classList.toggle("sb-write-grey", locked);
      tideForm.querySelectorAll("input,select,textarea,button").forEach(function (el) {
        el.disabled = locked;
      });
    }
    ["sb-grade-form", "sb-bind-form"].forEach(function (fid) {
      const f = document.getElementById(fid);
      if (f) f.classList.toggle("sb-write-grey", locked);
    });
    const sealBtns = document.querySelectorAll("[data-seal-id]");
    sealBtns.forEach(function (b) {
      b.disabled = locked;
      b.classList.toggle("sb-btn-disabled", locked);
    });
  }

  function sb12RenderPondRemark(st) {
    const remark = document.getElementById("sb-pond-sb12-remark");
    if (!remark || !st) return;
    const slipA = (st.slips || []).find(function (s) { return s.slip_no === "SB12-SLIP-A"; }) || (st.slips || [])[0];
    const acceptNo = st.acceptance ? st.acceptance.accept_no : (st.plate ? st.plate.accept_no : "");
    remark.setAttribute("data-sb-accept-no", acceptNo || "");
    remark.setAttribute("data-sb-zhusha-cooldown", slipA ? slipA.cooldown_until || "" : "");
    remark.innerHTML =
      '<span class="sb-sb12-remark-line">渡板钉平验收单编号：<b data-sb-accept-no-text>' + sb12Escape(acceptNo || "—") +
      "</b>（须钉板匠＋盐政双签，缺签双池写口灰）</span>" +
      '<span class="sb-sb12-remark-line">朱砂未干冷却时间：<b data-sb-zhusha-cooldown-text>' +
      sb12Escape(slipA ? slipA.cooldown_until || "—" : "—") +
      '</b>　计时器剩余 <b id="sb-zhusha-countdown" class="sb-countdown">--:--</b>（未归零禁翻盖邻池册）</span>' +
      '<span class="sb-sb12-remark-line">绑证停工铜牌：<b>' + sb12Escape(st.plate ? st.plate.plate_no : "—") + "</b>";
  }

  function sb12RenderSlips(st) {
    const tb = document.getElementById("sb-slip-tbody");
    if (!tb || !st) return;
    const ponds = st.plate && Array.isArray(st.plate.pond_codes) ? st.plate.pond_codes : ["NC-SB12A", "NC-SB12B"];
    if (!st.slips || !st.slips.length) {
      tb.innerHTML = '<tr><td colspan="7">暂无联绑册竹简</td></tr>';
      return;
    }
    tb.innerHTML = st.slips
      .map(function (s) {
        const other = ponds.filter(function (p) { return p !== s.pond_code; })[0] || (s.pond_code.indexOf("A") >= 0 ? "NC-SB12B" : "NC-SB12A");
        const wet = s.cooldown_remaining_seconds > 0;
        return (
          '<tr data-sb-slip-row="' + sb12Escape(s.slip_no) + '">' +
          "<td>" + sb12Escape(s.slip_no) + "</td>" +
          "<td>" + sb12Escape(s.pond_code) + "</td>" +
          '<td><span class="sb-zhusha">' + sb12Escape(s.zhusha_mark) + "</span></td>" +
          "<td>" + sb12Escape(s.stamped_at || "—") + "</td>" +
          "<td>" + sb12Escape(s.cooldown_until || "—") +
            ' <span class="sb-countdown" data-cooldown-until="' + sb12Escape(s.cooldown_until || "") + '"></span></td>' +
          '<td>' + (wet ? '<span class="sb-badge sb-badge-warn">朱印未干</span>' : '<span class="sb-badge sb-badge-ok">已干</span>') + "</td>" +
          '<td><button type="button" class="sb-btn sb-btn-mini" data-flip-slip="' + sb12Escape(s.slip_no) +
            '" data-target-pond="' + sb12Escape(other) + '"' + (wet ? " disabled" : "") +
            ">翻盖邻池册</button></td>" +
          "</tr>"
        );
      })
      .join("");

    tb.querySelectorAll("[data-flip-slip]").forEach(function (btn) {
      btn.addEventListener("click", async function () {
        const slipNo = btn.getAttribute("data-flip-slip");
        const target = btn.getAttribute("data-target-pond");
        try {
          await api("/api/sb12/slips/flip", {
            method: "POST",
            body: { slip_no: slipNo, target_pond_code: target },
          });
          showAlert("sb-ponds-alert", "邻池册翻盖已放行（朱印已干）", false);
          sb12PondsInit();
        } catch (err) {
          showAlert("sb-ponds-alert", "翻盖被挡：" + err.message, true);
        }
      });
    });

    if (sb12TickTimer) clearInterval(sb12TickTimer);
    const tick = function () {
      const nowMs = Date.now();
      document.querySelectorAll("[data-cooldown-until]").forEach(function (el) {
        const until = el.getAttribute("data-cooldown-until");
        if (!until) { el.textContent = ""; return; }
        const t = new Date(until.endsWith("Z") ? until : until + "Z").getTime();
        const remain = Math.max(0, Math.floor((t - nowMs) / 1000));
        el.textContent = "（剩 " + sb12FmtRemain(remain) + "）";
        const row = el.closest("tr");
        const btn = row ? row.querySelector("[data-flip-slip]") : null;
        if (btn) btn.disabled = remain > 0;
      });
      const cd = document.getElementById("sb-zhusha-countdown");
      if (cd) {
        const slipA = (st.slips || []).find(function (s) { return s.slip_no === "SB12-SLIP-A"; }) || (st.slips || [])[0];
        if (slipA) cd.textContent = sb12FmtRemain(slipA.cooldown_remaining_seconds);
      }
    };
    tick();
    sb12TickTimer = setInterval(tick, 1000);
  }

  async function sb12PondsInit() {
    try {
      const st = await sb12LoadStatus();
      sb12RenderPlateBanner("sb-plate-banner", st);
      sb12RenderPondRemark(st);
      sb12RenderSlips(st);
      sb12GateWriteControls(st);
    } catch (e) {
      console.error("sb12 ponds init failed", e);
    }
  }

  function sb12RenderCards(cards) {
    const tb = document.getElementById("sb-bind-card-tbody");
    if (!tb) return;
    if (!cards || !cards.length) {
      tb.innerHTML = '<tr><td colspan="6">暂无跨池绑证卡</td></tr>';
      return;
    }
    tb.innerHTML = cards
      .map(function (c) {
        const matchBadge = c.match
          ? c.status === "bound"
            ? '<span class="sb-badge sb-badge-ok">对照一致·已签发</span>'
            : '<span class="sb-badge sb-badge-warn">对照一致·待签发</span>'
          : '<span class="sb-badge sb-badge-danger">跨池误绑·拒绝</span>';
        const statusBadge =
          c.status === "bound" ? '<span class="sb-badge sb-badge-ok">bound</span>'
          : c.status === "rejected" ? '<span class="sb-badge sb-badge-danger">rejected</span>'
          : c.status === "void" ? '<span class="sb-badge sb-badge-black">void</span>'
          : '<span class="sb-badge sb-badge-warn">open</span>';
        return (
          '<tr data-sb-card-row="' + sb12Escape(c.card_no) + '" data-sb-match="' + !!c.match +
          '" data-sb-card-status="' + sb12Escape(c.status) + '" class="' + (c.match ? "" : "sb-row-mismatch") + '">' +
          "<td>" + sb12Escape(c.card_no) + "</td>" +
          "<td>" + sb12Escape(c.pond_code) + "</td>" +
          "<td>" + (c.seal_id == null ? "—" : c.seal_id) +
            (c.snapshot_seal_code ? '<br><small>' + sb12Escape(c.snapshot_seal_code) + "</small>" : "") + "</td>" +
          "<td>" + sb12Escape(c.snapshot_pond || "外键断裂") + "</td>" +
          "<td>" + matchBadge + "</td>" +
          "<td>" + statusBadge + "</td>" +
          "</tr>"
        );
      })
      .join("");
    const dl = document.getElementById("sb-card-options");
    if (dl) {
      dl.innerHTML = cards
        .map(function (c) {
          return '<option value="' + sb12Escape(c.card_no) + '">' +
            sb12Escape(c.card_no) + "｜卡面 " + sb12Escape(c.pond_code) + "｜快照 " +
            sb12Escape(c.snapshot_pond || "?") + "</option>";
        })
        .join("");
    }
  }

  function sb12InitBindForm() {
    const form = document.getElementById("sb-bind-form");
    if (!form || form.dataset.sbBound) return;
    form.dataset.sbBound = "1";
    const user = getUser();
    if (user.role !== "writer") {
      form.querySelectorAll("input,select,button").forEach(function (el) { el.disabled = true; });
      return;
    }
    form.addEventListener("submit", async function (ev) {
      ev.preventDefault();
      const fd = new FormData(form);
      try {
        const res = await api("/api/sb12/bind-issue", {
          method: "POST",
          body: {
            card_no: (fd.get("card_no") || "").toString().trim(),
            grade_class: fd.get("grade_class"),
            net_ton: parseFloat(fd.get("net_ton")),
            moisture_pct: parseFloat(fd.get("moisture_pct")),
          },
        });
        showAlert(
          "sb-crystal-alert",
          "甲式同事务池号对照通过，正式分级证已签发：" + (res.item && res.item.cert_code),
          false
        );
        pageCrystal();
      } catch (err) {
        showAlert("sb-crystal-alert", "绑证被拒（正式证零增）：" + err.message, true);
      }
    });
  }

  function sb12InitCertBlacklistDelegation() {
    const tb = document.getElementById("sb-cert-tbody");
    if (!tb || tb.dataset.sbDelegated) return;
    tb.dataset.sbDelegated = "1";
    tb.addEventListener("click", async function (ev) {
      const btn = ev.target.closest ? ev.target.closest("[data-sb-blacklist-cert]") : null;
      if (!btn) return;
      const certCode = btn.getAttribute("data-sb-blacklist-cert");
      btn.disabled = true;
      try {
        await api("/api/sb12/certs/blacklist", {
          method: "POST",
          body: { cert_code: certCode, reason: "saltbrine-12 错证作废，整证号拉黑" },
        });
        showAlert("sb-crystal-alert", "错证 " + certCode + " 已整证号拉黑并作废（当日不可再签发同号）", false);
        pageCrystal();
      } catch (err) {
        btn.disabled = false;
        showAlert("sb-crystal-alert", "拉黑失败：" + err.message, true);
      }
    });
  }

  async function sb12LoadPhoto(cardNo) {
    const mount = document.getElementById("sb-inspection-photo");
    if (!mount) return;
    try {
      const data = await api("/api/sb12/inspection-photo/" + encodeURIComponent(cardNo));
      mount.innerHTML =
        data.item.svg +
        '<p class="sb-photo-caption">留影 ' + sb12Escape(data.item.photo_id) +
        "：朱印与池号 " + sb12Escape((data.item.pond_codes || []).filter(Boolean).join(" / ")) +
        " 同框</p>";
    } catch (e) {
      mount.textContent = "留影加载失败：" + e.message;
    }
  }

  async function sb12CrystalInit() {
    try {
      const st = await sb12LoadStatus();
      sb12RenderPlateBanner("sb-crystal-plate-gate", st);
      sb12GateWriteControls(st);
      const cards = await api("/api/sb12/cards");
      sb12RenderCards(cards.items);
      sb12InitBindForm();
      sb12InitCertBlacklistDelegation();
      sb12LoadPhoto("SB12-CARD-012");
    } catch (e) {
      console.error("sb12 crystal init failed", e);
    }
  }

  async function sb12SealInit() {
    const notice = document.querySelector("[data-sb-seal-pk-notice]");
    if (!notice) return;
    try {
      const st = await sb12LoadStatus();
      if (st && st.plate && st.plate.status === "hung") {
        const line = document.createElement("p");
        line.className = "sb-sb12-lock-line";
        line.textContent = "当前停工铜牌 " + st.plate.plate_no + " 悬挂，覆盖池号 " +
          (Array.isArray(st.plate.pond_codes) ? st.plate.pond_codes.join("、") : st.plate.pond_codes) + "。";
        notice.appendChild(line);
      }
    } catch (_e) { /* 只读提示，失败不阻断封存页 */ }
  }

  function sb12RenderCrosscheck(item) {
    const box = document.getElementById("sb-mound-crosscheck-result");
    if (!box) return;
    if (item.mis_threaded) {
      box.className = "sb-crosscheck-result sb-crosscheck-red";
      box.innerHTML =
        '<div class="sb-crosscheck-head">⛔ 错证误串垛号：' + sb12Escape(item.cert_code) + "</div>" +
        "<ul>" + item.findings.map(function (f) { return "<li>" + sb12Escape(f) + "</li>"; }).join("") + "</ul>" +
        '<table class="sb-table"><thead><tr><th>坨号</th><th>垛位</th><th>入库吨</th></tr></thead><tbody>' +
        item.mounds.map(function (m) {
          return "<tr><td>" + sb12Escape(m.mound_code) + "</td><td>" + sb12Escape(m.yard_slot) +
            "</td><td>" + formatTon(m.stacked_ton) + "</td></tr>";
        }).join("") + "</tbody></table>" +
        '<p class="sb-form-hint">本页只核不入库；处置须回到结晶分级页对整证号拉黑。</p>';
    } else {
      box.className = "sb-crosscheck-result sb-crosscheck-ok";
      box.innerHTML = '<div class="sb-crosscheck-head">✓ 未发现错证异池串垛</div>' +
        "<p>证 " + sb12Escape(item.cert_code) + " 快照池号 " + sb12Escape(item.snapshot_pond || "—") +
        "，关联垛位：" + sb12Escape((item.yard_slots || []).join("、") || "无") + "</p>";
    }
  }

  async function sb12MoundsInit() {
    const btn = document.getElementById("sb-mound-crosscheck-btn");
    if (!btn || btn.dataset.sbBound) return;
    btn.dataset.sbBound = "1";
    btn.addEventListener("click", async function () {
      const input = document.getElementById("sb-crosscheck-cert");
      const box = document.getElementById("sb-mound-crosscheck-result");
      const code = (input && input.value || "").trim();
      if (!code) { if (box) box.textContent = "请输入错证号"; return; }
      if (box) box.textContent = "核对中…";
      try {
        const data = await api("/api/sb12/mound-crosscheck?cert_code=" + encodeURIComponent(code));
        sb12RenderCrosscheck(data.item);
      } catch (err) {
        if (box) { box.className = "sb-crosscheck-result sb-crosscheck-red"; box.textContent = "核对失败：" + err.message; }
      }
    });
  }

  function sb12RenderCorroboration(item) {
    const box = document.getElementById("sb-corroboration-result");
    if (!box) return;
    const head = item.mismatch_found
      ? '<div class="sb-crosscheck-head sb-strip-warn">⛔ 旁证链检出跨池误绑（朱印与池号错位）</div>'
      : '<div class="sb-crosscheck-head sb-strip-ok">✓ 旁证链池号一致</div>';
    box.innerHTML = head +
      '<ol class="sb-strip-list">' +
      item.strip.map(function (s) {
        return "<li><span class=\"sb-strip-stage\">" + sb12Escape(s.stage) + "</span>" +
          '<span class="sb-strip-label">' + sb12Escape(s.label) + "</span>" +
          '<span class="sb-strip-value">' + sb12Escape(s.value) + "</span></li>";
      }).join("") + "</ol>" +
      (item.traces && item.traces.length
        ? '<div class="sb-strip-traces">争用痕：' + item.traces.map(function (t) {
            return '<span class="sb-badge sb-badge-danger">' + sb12Escape(t.kind) + "</span>";
          }).join(" ") + "</div>"
        : "");
  }

  async function sb12EvaporateInit() {
    const btn = document.getElementById("sb-corroboration-btn");
    if (!btn || btn.dataset.sbBound) return;
    btn.dataset.sbBound = "1";
    btn.addEventListener("click", async function () {
      const input = document.getElementById("sb-corroboration-cert");
      const box = document.getElementById("sb-corroboration-result");
      const code = (input && input.value || "").trim();
      if (!code) { if (box) box.textContent = "请输入错证号"; return; }
      if (box) box.textContent = "调取旁证条中…";
      try {
        const data = await api("/api/sb12/cert-corroboration?cert_code=" + encodeURIComponent(code));
        sb12RenderCorroboration(data.item);
      } catch (err) {
        if (box) { box.className = "sb-corroboration-strip sb-crosscheck-red"; box.textContent = "旁证调取失败：" + err.message; }
      }
    });
  }

  /** 页面入口由 body[data-sb-page] 决定 */
  document.addEventListener("DOMContentLoaded", function () {
    const page = document.body.getAttribute("data-sb-page");
    const map = {
      login: pageLogin,
      index: pageIndex,
      ponds: pagePonds,
      evaporate: pageEvaporate,
      seal: pageSeal,
      crystal: pageCrystal,
      mounds: pageMounds,
      ship: pageShip,
      stubs: pageStubs,
    };
    if (page && map[page]) {
      map[page]().catch(function (err) {
        console.error(err);
        if (page !== "login") {
          showAlert("sb-global-alert", err.message || "加载失败", true);
        }
      });
    }
  });

  window.SaltbrineUI = {
    api: api,
    getToken: getToken,
    requireAuth: requireAuth,
    mountTopbar: mountTopbar,
    showAlert: showAlert,
    renderTable: renderTable,
  };
})();