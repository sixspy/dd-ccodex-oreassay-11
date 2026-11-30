window.OADashboard = {
  props: ["refreshKey"],
  data() { return { d: null, err: "" }; },
  watch: { refreshKey() { this.load(); } },
  async mounted() { await this.load(); },
  methods: {
    async load() {
      try { this.d = await OAApi.dashboard(); this.err = ""; }
      catch (e) { this.err = e.message; }
    }
  },
  template: `
  <div class="view-dashboard">
    <h2 class="section-title">化验交割总览</h2>
    <div class="msg err" v-if="err">{{ err }}</div>
    <div class="guard-banner violation" v-if="d && !d.single_cert_integrity_ok">
      总览单证联检报红：{{ d.single_cert_violations }} 个封样同挂双有效正式品位证，证册单行铁律被破坏，不得按齐套有效放行。
      <div v-for="v in d.single_cert_violation_samples" :key="v.sample_id">
        · 封样 {{ v.sample_code }}（#{{ v.sample_id }}）正式行 {{ v.official_rows }}
      </div>
    </div>
    <div class="guard-banner clean" v-else-if="d">
      单证单行联检通过：所有封样正式品位证均为单行；影子草案 {{ d.shadow_grade_drafts }} 份单列，不计正式口径。
    </div>
    <div class="grid-cards" v-if="d">
      <div class="stat" v-for="(v,k) in statMap" :key="k"><div class="k">{{ k }}</div><div class="v">{{ v }}</div></div>
    </div>
    <div class="panel" v-if="d">
      <h3>业务骨架</h3>
      <p>{{ d.skeleton }}</p>
      <h3>H3 备择写路径</h3>
      <ul><li v-for="(h,i) in d.h3_candidates" :key="i">{{ h }}</li></ul>
      <h3>矿批状态分布</h3>
      <div class="grid-cards">
        <div class="stat" v-for="(v,k) in d.lots_by_status" :key="k">
          <div class="k">{{ k }}</div><div class="v">{{ v }}</div>
        </div>
      </div>
      <h3>oreassay-11 单证双行闸案</h3>
      <p class="muted">主链路：同封样禁止两行正式品位证。甲路径第二正式证整笔拒写零增回滚；乙路径第二意图只落影子草案、裁决后原子升正。总览不把双证当齐套，不靠影子凑绿。</p>
    </div>
  </div>`,
  computed: {
    statMap() {
      if (!this.d) return {};
      const d = this.d;
      return {
        "矿山": d.mines,
        "矿批": d.ore_lots,
        "已封样": d.samples_sealed,
        "待封样": d.samples_draft,
        "正式证": d.official_grade_certs,
        "影子草案": d.shadow_grade_drafts,
        "单证违例": d.single_cert_violations,
        "扣湿锁定": d.moisture_locked,
        "交割回写": d.settle_posted,
        "发运放行": d.ship_released,
        "在检批次": d.assay_running,
        "开放退样": d.open_rejects,
        "化验台": d.lab_benches,
      };
    },
  },
};
