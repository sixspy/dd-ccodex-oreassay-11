window.OAAssays = {
  props: ["refreshKey"],
  data() { return { rows: [], err: "", loading: false, filter: "" }; },
  computed: {
    filtered() {
      const q = this.filter.trim().toLowerCase();
      if (!q) return this.rows;
      return this.rows.filter((r) => JSON.stringify(r).toLowerCase().includes(q));
    },
    dualRows() {
      return this.rows.filter((r) => (r.sample_official_cert_count || 0) > 1);
    }
  },
  watch: { refreshKey() { this.load(); } },
  async mounted() { await this.load(); },
  methods: {
    async load() {
      this.loading = true;
      try { this.rows = await OAApi.assays(); this.err = ""; }
      catch (e) { this.err = e.message; }
      finally { this.loading = false; }
    },
    rowClass(row) {
      const s = row.status;
      if ((row.sample_official_cert_count || 0) > 1) return "row-bad";
      if (s === "sealed" || s === "locked" || s === "posted" || s === "released" || s === "completed") return "row-ok";
      if (s === "draft" || s === "open" || s === "running" || s === "pending") return "row-warn";
      if (s === "rejected" || s === "voided") return "row-bad";
      return "";
    },
    certText(row) {
      const n = row.sample_official_cert_count || 0;
      if (n > 1) return `违例·${n} 正式`;
      if (n === 1) return "单行正式";
      return "无正式";
    }
  },
  template: `
  <div class="view-assays">
    <div class="view-head">
      <h2 class="section-title">化验台账</h2>
      <input class="filter-input" v-model="filter" placeholder="筛选关键字…" />
    </div>
    <div class="guard-banner violation" v-if="dualRows.length">
      化验主管禁止双行入库：{{ dualRows.length }} 条化验对应的封样存在双正式品位证，同封样禁止两行正式品位证。
    </div>
    <div class="guard-banner clean" v-else>
      化验主管单证闸：一启封样仅一正式证，双证必拦；第二正式证请求整笔拒写并留审计，交班附证册唯一索引。
    </div>
    <div class="msg err" v-if="err">{{ err }}</div>
    <p class="hint" v-if="loading">加载中…</p>
    <div class="table-wrap" v-else>
      <table class="data-table">
        <thead><tr><th>code</th><th>sample_code</th><th>status</th><th>cu_pct</th><th>fe_pct</th><th>封样正式证</th></tr></thead>
        <tbody>
          <tr v-for="row in filtered" :key="row.id" :class="rowClass(row)">
            <td>{{ row.code }}</td><td>{{ row.sample_code }}</td><td>{{ row.status }}</td><td>{{ row.cu_pct }}</td><td>{{ row.fe_pct }}</td>
            <td>
              <span class="badge" :class="(row.sample_official_cert_count||0) > 1 ? 'guard-bad' : (row.sample_official_cert_count === 1 ? 'guard-ok' : '')">{{ certText(row) }}</span>
            </td>
          </tr>
        </tbody>
      </table>
      <p class="foot" v-if="!filtered.length">暂无记录。</p>
      <p class="foot">共 {{ filtered.length }} 条 · 接口 /api/assays · 双证必拦，证册当班只容一行正式</p>
    </div>
    <section class="panel help">
      <h3>证线专席交班</h3>
      <p>双证必拦：同封样第二张正式品位证一律 409 拒写，正式证区零增回滚。</p>
      <p>交班附证册唯一索引 idx_grade_certs_single_official，地址级部分唯一，影子与废证不占名额。</p>
    </section>
  </div>`
};
