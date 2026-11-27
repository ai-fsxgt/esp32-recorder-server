const menus = [
  {
    path: "/devices",
    name: "Devices",
    title: "设备",
    icon: "ri/router-line",
    component: () => import("@/views/devices/index.vue")
  },
  {
    path: "/rooms",
    name: "Rooms",
    title: "会议室",
    icon: "ri/building-line",
    component: () => import("@/views/rooms/index.vue")
  },
  {
    path: "/meetings",
    name: "Meetings",
    title: "会议",
    icon: "ri/mic-line",
    component: () => import("@/views/meetings/index.vue")
  },
  {
    path: "/logs",
    name: "Logs",
    title: "日志",
    icon: "ri/file-text-line",
    component: () => import("@/views/logs/index.vue")
  },
  {
    path: "/firmware",
    name: "Firmware",
    title: "固件",
    icon: "ri/upload-cloud-line",
    component: () => import("@/views/firmware/index.vue")
  }
];

export default menus.map(({ path, name, title, icon, component }, index) => ({
  path,
  redirect: `${path}/index`,
  meta: { icon, title, rank: index + 1 },
  children: [{ path: `${path}/index`, name, component, meta: { title } }]
})) satisfies Array<RouteConfigsTable>;
