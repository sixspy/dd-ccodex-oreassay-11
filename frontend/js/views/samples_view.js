window.OASamples = {
  props: ["refreshKey"],
  data() { return { rows: [], err: "", loading: false, filter: "" }; },
  computed: {
    filtered() {
      const q = this.filter.trim().toLowerCase();
      if (!q) return this.rows;
      return this.rows.filter((r) => JSON.stringify(r).toLowerCase().includes(q));
    },
    violationCount() {
      return this.rows.filter((r) => r.single_cert_violation).length;
    }
  },
  watch: { refreshKey() { this.load(); } },
  async mounted() { await this.load(); },
  methods: {
    async load() {
      this.loading = true;
      try { this.rows = await OAApi.samples(); this.err = ""; }
      catch (e) { this.err = e.message; }
      finally { this.loading = false; }
    },
    rowClass(row) {
      const s = row.status;
      if (row.single_cert_violation) return "row-bad";
      if (s === "sealed" || s === "locked" || s === "posted" || s === "released") return "row-ok";
      if (s === "draft" || s === "open" || s === "running") return "row-warn";
      if (s === "rejected" || s === "voided") return "row-bad";
      return "";
    },
    certBadge(row) {
      if (row.single_cert_violation) return { cls: "guard-bad", text: `违例 ${row.official_cert_count} 正式` };
      if (row.official_cert_count === 1) return { cls: "guard-ok", text: "单行正式" };
      if (row.shadow_cert_count > 0) return { cls: "guard-shadow", text: `影子 ${row.shadow_cert_count} 草案` };
      return { cls: "", text: "无正式证" };
    }
  },
  template: `
  <div class="view-samples">
    <div class="view-head">
      <h2 class="section-title">封样台账</h2>
      <input class="filter-input" v-model="filter" placeholder="筛选关键字…" />
    </div>
    <div class="guard-banner violation" v-if="violationCount">
      单证双行闸案告警：{{ violationCount }} 个封样挂双正式品位证，同封样禁止两行正式品位证，证册正式行须回滚至单行。
    </div>
    <div class="guard-banner clean" v-else>
      当班铁律：一启封样仅一正式证。封样页按封样地址核正式证行数，影子草案单列不占正式名额。
    </div>
    <div class="msg err" v-if="err">{{ err }}</div>
    <p class="hint" v-if="loading">加载中…</p>
    <div class="table-wrap" v-else>
      <table class="data-table">
        <thead><tr><th>code</th><th>lot_code</th><th>status</th><th>weight_kg</th><th>sealed_at</th><th>正式证行</th><th>影子草案</th><th>单证闸</th></tr></thead>
        <tbody>
          <tr v-for="row in filtered" :key="row.id" :class="rowClass(row)">
            <td>{{ row.code }}</td><td>{{ row.lot_code }}</td><td>{{ row.status }}</td><td>{{ row.weight_kg }}</td><td>{{ row.sealed_at }}</td>
            <td>{{ row.official_cert_count }}</td><td>{{ row.shadow_cert_count }}</td>
            <td><span class="badge" :class="certBadge(row).cls">{{ certBadge(row).text }}</span></td>
          </tr>
        </tbody>
      </table>
      <p class="foot" v-if="!filtered.length">暂无记录。</p>
      <p class="foot">共 {{ filtered.length }} 条 · 接口 /api/samples · 争用占位键前缀「单证互斥」</p>
    </div>
    <section class="panel help">
      <h3>当班说明册（oreassay-11）</h3>
      <p>同封样禁止两行正式品位证须写进当班说明册：一启封样一证本篇单行，不借影子映证句。</p>
      <p>并发双抢时争用输方不写正式占，痕在锁册；退样作废正式证后腾出单证互斥占位，方可换发单行新证。</p>
    </section>
  </div>`
};
