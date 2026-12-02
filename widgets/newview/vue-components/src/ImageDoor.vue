<template>
  <span class="fid">
    <v-btn ref="btn" variant="text" color="primary" size="small" icon :title="title"
           :active="open" @click="toggleOpen">
      <v-icon size="20">mdi-monitor-screenshot</v-icon>
    </v-btn>
    <Teleport to="body">
      <div v-if="open" class="fid-scrim" @click.self="open = false">
        <div ref="pop" class="fp-dialog fid-pop" :style="place" role="dialog" aria-label="3D image"
             tabindex="-1" @keydown.esc="open = false">
          <div class="fp-dialog-head"><span class="fp-title">3D image</span></div>
          <div class="fid-rows">
            <fp-select label="At most" :model-value="resolution" :options="resolutions"
                       title="The most pixels a 3D view is drawn at: a larger view is drawn smaller, its proportions kept, and stretched back by the browser"
                       @update:model-value="(v) => $emit('pick-resolution', v)" />
            <label class="fp-lab" :title="movingTitle">
              <span>While moving</span>
              <fp-seg :model-value="moving" :options="movingOptions" :title="movingTitle"
                      @update:model-value="(v) => $emit('pick-moving', v)" />
            </label>
          </div>
        </div>
      </div>
    </Teleport>
  </span>
</template>

<script>
/*
 * The top bar's door to how the 3D views draw their image, beside the doors
 * to the views: a click opens a pop-over with the most pixels a view is
 * drawn at (one list, a resolution standard's name and size per option) and
 * what a view draws while it moves (a decimated copy, smoother, or the whole
 * geometry, exact). Both apply at once to every view of the session.
 *
 * Pure display, like every widget here:
 *   props in   — resolutions [{value, label, title}], resolution (the value chosen), moving ("simplified" |
 *                "full"), title
 *   events out — pick-resolution(value), pick-moving(value)
 */
import FpSelect from "../../../_shared/components/FpSelect.vue";
import FpSeg from "../../../_shared/components/FpSeg.vue";
import { popPlace } from "../../../_shared/popPlace.js";

const WIDTH = 300;
const MOVING = [
  { value: "simplified", label: "Simplified",
    title: "A decimated copy of the geometry while a view moves, the whole on release: smoother" },
  { value: "full", label: "Full",
    title: "The whole geometry while a view moves: exact, slower on a server without a graphics card" },
];

export default {
  name: "ImageDoor",
  components: { FpSelect, FpSeg },
  props: {
    resolutions: { type: Array, default: () => [] },
    resolution: { type: String, default: "" },
    moving: { type: String, default: "simplified" },
    title: { type: String, default: "3D image — its resolution, and what a view draws while it moves" },
  },
  emits: ["pick-resolution", "pick-moving"],
  data() {
    return { open: false, place: {}, movingOptions: MOVING };
  },
  computed: {
    movingTitle() {
      return "What a 3D view draws while it moves: a decimated copy (smoother) or the whole geometry (exact)";
    },
  },
  methods: {
    toggleOpen() {
      if (this.open) {
        this.open = false;
        return;
      }
      const btn = this.$refs.btn && (this.$refs.btn.$el || this.$refs.btn);
      this.place = btn ? popPlace(btn, WIDTH, 150) : {};
      this.open = true;
      this.$nextTick(() => this.$refs.pop && this.$refs.pop.focus());
    },
  },
};
</script>

<style>
@import "../../../_shared/panel.css";
</style>

<style scoped>
.fid { display: inline-flex; }
.fid-scrim { position: fixed; inset: 0; z-index: 2400; }
.fid-pop { position: fixed; outline: none; }
.fid-rows { display: flex; flex-direction: column; gap: 10px; padding: 12px; }
.fid-rows .fp-lab { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
</style>
