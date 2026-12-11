window.DrumPages = window.DrumPages || {};

window.DrumPages.LoadPage = {
  props: ["token", "active"],
  data: function () {
    return {
      channels: [],
      health: { on: true, state: "ok", text: "健康", alarm_channels: [] },
      rejects: [],
      windowMs: 1000,
      armed: 0,
      message: "",
    };
  },
  watch: {
    active: function (value) {
      if (value) this.reload();
    },
  },
  mounted: function () {
    this.reload();
  },
  methods: {
    async reload() {
      const result = await window.DrumApi("/api/loadboard?window_ms=" + this.windowMs, {}, this.token);
      if (result.status !== 200) {
        this.message = "负载板没有取到数";
        return;
      }
      this.channels = result.data.channels || [];
      this.health = result.data.health || this.health;
      this.armed = result.data.armed_cuts || 0;
      const traces = await window.DrumApi("/api/loadboard/rejects", {}, this.token);
      this.rejects = (traces.data && traces.data.rows) || [];
      this.message = "";
    },
    width(item) {
      const pct = Math.max(0, Math.min(item.load_pct, 100));
      return pct + "%";
    },
    mark(item) {
      return Math.max(0, Math.min(item.threshold_pct, 100)) + "%";
    },
  },
  template: `
    <section class="duct-wrap" style="padding:16px 18px 28px">
      <h2>总线负载板</h2>
      <p>灯色按占用时间除以窗口。越过门槛是越阈，不会再亮成平稳绿。</p>
      <p class="banner" :class="{ bad: !health.on }">
        健康灯{{ health.on ? "亮着：各通道负载均在当班阈值内。" : "熄灭：" + health.alarm_channels.join("、") + " 越过当班阈值。" }}
        甲路径口径：越阈通道的投喂拒写正式册，只留下方拒写痕迹。
      </p>
      <div class="filters">
        <label>窗口毫秒 <input v-model.number="windowMs" type="number" min="100" /></label>
        <button class="line" type="button" @click="reload">重算</button>
        <span class="mono">切口武装 {{ armed }}</span>
      </div>
      <article v-for="item in channels" :key="item.channel" class="duct">
        <header>
          <strong>{{ item.channel }} · {{ item.note }}</strong>
          <span class="lamp" :class="item.tone">{{ item.lamp }} {{ item.load_pct }}%</span>
        </header>
        <div class="track">
          <div class="fill" :class="item.tone" :style="{ width: width(item) }"></div>
          <i class="mark" :style="{ left: mark(item) }"></i>
        </div>
        <p class="mono">
          门槛 {{ item.threshold_pct }}%　标称采样 {{ item.sample_nominal }}　数据采样 {{ item.sample_data }}
          · 标称位 {{ item.nom_bits }}　数据位 {{ item.dat_bits }}
        </p>
      </article>
      <h2>拒写痕迹</h2>
      <p>越阈期间被闸门挡在正式册外的帧，整笔留痕，不进正式册也不进废帧匣。</p>
      <table>
        <thead>
          <tr><th>时刻</th><th>通道</th><th>标识</th><th>序号</th><th>负载/门槛</th><th>值班</th></tr>
        </thead>
        <tbody>
          <tr v-for="row in rejects" :key="row.id" class="reject-row">
            <td>{{ row.wall_text }}</td>
            <td>{{ row.channel }}</td>
            <td class="mono">{{ row.arbitration_hex }}</td>
            <td class="mono">{{ row.sequence }}</td>
            <td class="mono">{{ row.load_pct }}% / {{ row.threshold_pct }}%</td>
            <td>{{ row.operator_name }}</td>
          </tr>
        </tbody>
      </table>
      <p v-if="!rejects.length">还没有拒写痕迹。</p>
      <p v-if="message" class="banner bad">{{ message }}</p>
    </section>
  `,
};
