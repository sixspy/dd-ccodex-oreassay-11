window.OAGrades = {
  props: ["refreshKey"],
  data() { return { rows: [], err: "", loading: false, filter: "" }; },
  computed: {
    filtered() {
      const q = this.filter.trim().toLowerCase();
      if (!q) return this.rows;
      return this.rows.filter((r) => JSON.stringify(r).toLowerCase().includes(q));
    },
    violationSamples() {
      // 同封样双有效正式证：地址级违例集合（影子/废证不计）
      const map = new Map();
      for (const r of this.rows) {
        if (r.cert_kind === "official" && r.status === "active") {
          map.set(r.sample_id, (map.get(r.sample_id) || 0) + 1);
        }
      }
      return new Set([...map.entries()].filter(([, n]) => n > 1).map(([id]) => id));
    },
    officialCount() {
      return this.rows.filter((r) => r.cert_kind === "official" && r.status === "active").length;
    },
    shadowCount() {
      return this.rows.filter((r) => r.cert_kind === "shadow" && r.status === "active").length;
    }
  },
  watch: { refreshKey() { this.load(); } },
  async mounted() { await this.load(); },
  methods: {
    async load() {
      this.loading = true;
      try { this.rows = await OAApi.grades(); this.err = ""; }
      catch (e) { this.err = e.message; }
      finally { this.loading = false; }
    },
    rowClass(row) {
      const s = row.status;
      if (s === "voided") return "row-bad";
      if (s === "sealed" || s === "locked" || s === "posted" || s === "released") return "row-ok";
      if (s === "draft" || s === "open" || s === "running") return "row-warn";
      // 影子草案不套正式绿，避免假绿
      if (row.cert_kind === "shadow") return "row-warn";
      // 同封样双正式违例行显红，禁止品位证页叠绿
      if (row.cert_kind === "official" && this.violationSamples.has(row.sample_id)) return "row-bad";
      if (row.cert_kind === "official" && s === "active") return "row-ok";
      if (s === "rejected") return "row-bad";
      return "";
    },
    badge(row) {
      if (row.cert_kind === "shadow" && row.status === "active") {
        return { cls: "guard-shadow", text: "影子草案·不占正式" };
      }
      if (row.cert_kind === "official" && this.violationSamples.has(row.sample_id)) {
        return { cls: "guard-bad", text: "单证违例·双正式" };
      }
      if (row.cert_kind === "official" && row.status === "active") {
        return { cls: "guard-ok", text: "单行正式" };
      }
      if (row.status === "voided" || row.cert_kind === "voided") {
        return { cls: "guard-bad", text: "已作废" };
      }
      return null;
    }
  },
  template: `
  <div class="view-grades">
    <div class="view-head">
      <h2 class="section-title">品位证台账</h2>
      <input class="filter-input" v-model="filter" placeholder="筛选关键字…" />
    </div>
    <div class="guard-banner violation" v-if="violationSamples.size">
      证册单行铁律告警：{{ violationSamples.size }} 个封样存在两行及以上有效正式品位证，同封样禁止两行正式品位证，须立即作废至单行。
    </div>
    <div class="guard-banner clean" v-else>
      证册单行铁律：一启封样仅一正式证（正式 {{ officialCount }} 行 · 影子草案 {{ shadowCount }} 行，影子不计正式口径）。同封样第二正式证整笔拒写并审计。
    </div>
    <div class="msg err" v-if="err">{{ err }}</div>
    <p class="hint" v-if="loading">加载中…</p>
    <div class="table-wrap" v-else>
      <table class="data-table">
        <thead><tr><th>code</th><th>sample_code</th><th>cert_kind</th><th>cu_grade</th><th>status</th><th>单证闸</th></tr></thead>
        <tbody>
          <tr v-for="row in filtered" :key="row.id" :class="rowClass(row)">
            <td>{{ row.code }}</td><td>{{ row.sample_code }}</td><td>{{ row.cert_kind }}</td><td>{{ row.cu_grade }}</td><td>{{ row.status }}</td>
            <td><span class="badge" :class="badge(row)?.cls" v-if="badge(row)">{{ badge(row).text }}</span><span v-else class="muted">—</span></td>
          </tr>
        </tbody>
      </table>
      <p class="foot" v-if="!filtered.length">暂无记录。</p>
      <p class="foot">共 {{ filtered.length }} 条 · 接口 /api/grades · 同封样正式证唯一索引 idx_grade_certs_single_official</p>
    </div>
    <section class="panel help">
      <h3>当班说明（oreassay-11 单证双行闸案）</h3>
      <p>同封样禁止两行正式品位证：一启封样仅一正式证，化验主管禁止双行入库；第二行须拒写并审计。</p>
      <p>第二证意图只落影子草案，裁决后原子升正；已有正式证时升正拒写，正式证区零改。影子草案不贴正式绿。</p>
    </section>
  </div>`
};
