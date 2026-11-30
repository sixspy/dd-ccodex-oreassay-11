window.OALots = {
  props: ["refreshKey"],
  data() { return { rows: [], samples: [], err: "", loading: false, filter: "" }; },
  computed: {
    sampleByLot() {
      const m = new Map();
      for (const s of this.samples) {
        if (!m.has(s.lot_id)) m.set(s.lot_id, []);
        m.get(s.lot_id).push(s);
      }
      return m;
    },
    violationLotIds() {
      const ids = new Set();
      for (const s of this.samples) {
        if (s.single_cert_violation) ids.add(s.lot_id);
      }
      return ids;
    },
    filtered() {
      const q = this.filter.trim().toLowerCase();
      if (!q) return this.rows;
      return this.rows.filter((r) => JSON.stringify(r).toLowerCase().includes(q));
    }
  },
  watch: { refreshKey() { this.load(); } },
  async mounted() { await this.load(); },
  methods: {
    async load() {
      this.loading = true;
      try {
        const [lots, samples] = await Promise.all([OAApi.lots(), OAApi.samples()]);
        this.rows = lots;
        this.samples = samples;
        this.err = "";
      } catch (e) { this.err = e.message; }
      finally { this.loading = false; }
    },
    rowClass(row) {
      const s = row.status;
      if (this.violationLotIds.has(row.id)) return "row-bad";
      if (s === "sealed" || s === "locked" || s === "posted" || s === "released") return "row-ok";
      if (s === "draft" || s === "open" || s === "running" || s === "assaying" || s === "settling") return "row-warn";
      if (s === "rejected" || s === "voided" || s === "closed") return "row-bad";
      return "";
    },
    lotCertSummary(row) {
      const ss = this.sampleByLot.get(row.id) || [];
      const official = ss.reduce((n, s) => n + (s.official_cert_count || 0), 0);
      const shadow = ss.reduce((n, s) => n + (s.shadow_cert_count || 0), 0);
      const violation = ss.some((s) => s.single_cert_violation);
      return { official, shadow, violation };
    }
  },
  template: `
  <div class="view-lots">
    <div class="view-head">
      <h2 class="section-title">矿批台账</h2>
      <input class="filter-input" v-model="filter" placeholder="筛选关键字…" />
    </div>
    <div class="guard-banner violation" v-if="violationLotIds.size">
      矿批页单证联检：{{ violationLotIds.size }} 个矿批下属封样存在双正式品位证，同封样禁止两行正式品位证，邻线总览不得按齐套显绿。
    </div>
    <div class="guard-banner clean" v-else>
      矿批页按封样聚合证况：正式证仅认单行 active，影子草案与作废证不计入齐套。
    </div>
    <div class="msg err" v-if="err">{{ err }}</div>
    <p class="hint" v-if="loading">加载中…</p>
    <div class="table-wrap" v-else>
      <table class="data-table">
        <thead><tr><th>code</th><th>mine_name</th><th>ore_kind</th><th>gross_tonnes</th><th>status</th><th>批内正式证</th><th>影子草案</th><th>单证闸</th></tr></thead>
        <tbody>
          <tr v-for="row in filtered" :key="row.id" :class="rowClass(row)">
            <td>{{ row.code }}</td><td>{{ row.mine_name }}</td><td>{{ row.ore_kind }}</td><td>{{ row.gross_tonnes }}</td><td>{{ row.status }}</td>
            <td>{{ lotCertSummary(row).official }}</td><td>{{ lotCertSummary(row).shadow }}</td>
            <td>
              <span class="badge guard-bad" v-if="lotCertSummary(row).violation">违例·双正式</span>
              <span class="badge guard-ok" v-else-if="lotCertSummary(row).official > 0">单行正式</span>
              <span class="badge guard-shadow" v-else-if="lotCertSummary(row).shadow > 0">仅影子</span>
              <span class="muted" v-else>—</span>
            </td>
          </tr>
        </tbody>
      </table>
      <p class="foot" v-if="!filtered.length">暂无记录。</p>
      <p class="foot">共 {{ filtered.length }} 条 · 接口 /api/lots + /api/samples 联检 · 假绿枪不沾本册</p>
    </div>
    <section class="panel help">
      <h3>台位取舍声明（oreassay-11）</h3>
      <p>甲路径：同封样双正式证第二行整笔拒写，证册正式行零增回滚。乙路径：第二证意图只落影子草案，正式证区零改，裁决后原子升正。两边口径不混用。</p>
    </section>
  </div>`
};
