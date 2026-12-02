import NewViewDialog from "./NewViewDialog.vue";
import ViewsDoor from "./ViewsDoor.vue";
import ImageDoor from "./ImageDoor.vue";

const components = { NewViewDialog, ViewsDoor, ImageDoor };

export function install(Vue) {
  Object.keys(components).forEach((name) => {
    Vue.component(name, components[name]);
  });
}
