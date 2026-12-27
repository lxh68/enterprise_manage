import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  resolve: { dedupe: ['vue', 'element-plus'] },
  base: '/logistics/web/',
  build: { outDir: '../web/dist', emptyOutDir: true },
})
