import { VitePWA } from "vite-plugin-pwa";
import { defineConfig } from "vite";
import tailwindcss from "@tailwindcss/vite";
export default defineConfig({
  plugins: [
    tailwindcss(),
    VitePWA({
      registerType: "autoUpdate",
      manifest: {
        name: "NovelStudio 写作台",
        short_name: "NovelStudio",
        theme_color: "#176458",
        icons: [{ src: "/pen.svg", sizes: "any", type: "image/svg+xml" }],
      },
      workbox: { navigateFallbackDenylist: [new RegExp("^/api/")] },
    }),
  ],
  server: { host: "127.0.0.1", proxy: { "/api": "http://127.0.0.1:8000" } },
});
