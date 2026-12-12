import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'
import tailwindcss from '@tailwindcss/vite'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = dirname(fileURLToPath(import.meta.url))
const rootEnvDir = resolve(__dirname, '..')

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, rootEnvDir, '')
  const entityInformationEnabled = ['1', 'true', 'yes', 'y', 'on'].includes(
    String(env.ENTITY_INFORMATION_ENABLED || 'false').trim().toLowerCase(),
  )

  return {
    // 生产与开发统一：页面、静态资源和深链都在 /smc/ 下，接口走同源 /smc_api。
    base: '/smc/',
    plugins: [
      vue(),
      tailwindcss(),
      {
        name: 'settings-build-status',
        apply: 'build',
        generateBundle() {
          this.emitFile({
            type: 'asset',
            fileName: 'settings-build.json',
            source: JSON.stringify({ ENTITY_INFORMATION_ENABLED: entityInformationEnabled }),
          })
        },
      },
    ],
    // Charts.css 使用 @property 自定义属性，lightningcss 压缩器无法解析其语法，
    // 改用 esbuild 压缩 CSS。
    build: {
      cssMinify: 'esbuild',
    },
    define: {
      __ENTITY_INFORMATION_ENABLED__: JSON.stringify(entityInformationEnabled),
    },
    server: {
      host: env.FRONTEND_HOST || '127.0.0.1',
      port: Number(env.FRONTEND_PORT || 5173),
      proxy: {
        // 浏览器只看到 /smc_api；开发代理把它转成内部 /api。
        // Cookie 也要落到 /smc_api：后端按 /api 下发时，浏览器否则永远不会在 /smc_api 请求里带上会话。
        '/smc_api': {
          target: env.VITE_API_PROXY_TARGET || 'http://localhost:8000',
          changeOrigin: true,
          timeout: 0,
          proxyTimeout: 0,
          rewrite: (path) => path.replace(/^\/smc_api/, '/api'),
          cookiePathRewrite: { '/api': '/smc_api', '/api/': '/smc_api/' },
          configure(proxy) {
            proxy.on('proxyReq', (outgoing, request) => {
              for (const name of ['x-settings-client', 'x-settings-authority', 'forwarded', 'x-forwarded-for', 'x-forwarded-host', 'x-forwarded-proto', 'x-upload-admission']) {
                outgoing.removeHeader(name)
              }
              outgoing.setHeader('x-settings-client', request.socket.remoteAddress || 'unknown')
              const protocol = request.socket.encrypted ? 'https' : 'http'
              outgoing.setHeader('x-settings-authority', `${protocol}://${request.headers.host || ''}`)
            })
          },
        },
      },
    },
  }
})
