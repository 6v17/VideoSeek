import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The build is loaded from the videoseek-web:// URL scheme, so every asset URL
// must stay relative to the document (no leading "/").
export default defineConfig({
  base: './',
  plugins: [react()],
  build: {
    // Output goes where the app looks for it (get_resource_path) and where
    // build_release.ps1 stages resources from; resources/ is outside the
    // vite root, so emptyOutDir has to be said out loud.
    outDir: '../resources/web_editor',
    emptyOutDir: true,
    target: 'es2022',
  },
  server: {
    port: 5173,
    strictPort: true,
  },
})
