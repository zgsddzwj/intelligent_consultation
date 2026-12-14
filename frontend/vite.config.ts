import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import { visualizer } from 'rollup-plugin-visualizer'
import path from 'node:path'

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  // 代理目标默认本机后端，可通过 .env 的 VITE_API_PROXY_TARGET 覆盖
  const env = loadEnv(mode, process.cwd(), '')
  const apiProxyTarget = env.VITE_API_PROXY_TARGET || 'http://localhost:8088'

  return {
  plugins: [
    react(),
    // 仅在 ANALYZE=true 时启用包体积分析
    mode === 'analyze' && visualizer({
      open: true,
      gzipSize: true,
      brotliSize: true,
    }),
  ],
  server: {
    port: 3000,
    proxy: {
      '/api': {
        target: apiProxyTarget,
        changeOrigin: true,
      },
      '/voice_files': {
        target: apiProxyTarget,
        changeOrigin: true,
      },
    },
  },
  build: {
    // 启用源码映射（生产环境可关闭以提升构建速度）
    sourcemap: mode !== 'production',
    // 代码分割策略
    rollupOptions: {
      output: {
        // 手动分块策略：将大型第三方库拆分为独立 chunk
        // Vite 6 / Rollup 4：避免循环依赖，底层工具包跟随其消费者分块
        manualChunks(id) {
          // 图谱可视化（含整个d3家族，体积大）
          if (id.includes('node_modules/react-force-graph') || id.includes('node_modules/force-graph') || id.includes('node_modules/d3-')) {
            return 'graph-viz'
          }
          // Markdown渲染链（unified/remark/micromark全家桶，稳定依赖独立分包）
          if (
            id.includes('node_modules/react-markdown') ||
            id.includes('node_modules/remark') ||
            id.includes('node_modules/micromark') ||
            id.includes('node_modules/mdast') ||
            id.includes('node_modules/hast') ||
            id.includes('node_modules/unified') ||
            id.includes('node_modules/unist') ||
            id.includes('node_modules/vfile')
          ) {
            return 'markdown'
          }
          // React 生态核心库 + 其底层依赖（避免 react → vendor → react 循环）
          if (
            id.includes('node_modules/react/') ||
            id.includes('node_modules/react-dom/') ||
            id.includes('node_modules/react-router') ||
            id.includes('node_modules/scheduler/') ||
            id.includes('node_modules/object-assign') ||
            id.includes('node_modules/loose-envify')
          ) {
            return 'react-core'
          }
          // Ant Design 组件库体积较大，单独拆分（含 rc-* 底层组件）
          if (id.includes('node_modules/antd') || id.includes('node_modules/@ant-design') || id.includes('node_modules/rc-')) {
            return 'antd'
          }
          // 其他 node_modules 按通用 vendor 打包
          if (id.includes('node_modules')) {
            return 'vendor'
          }
        },
        // 静态资源命名规则，便于缓存
        chunkFileNames: 'assets/js/[name]-[hash].js',
        entryFileNames: 'assets/js/[name]-[hash].js',
        assetFileNames: (assetInfo) => {
          // Vite 6: assetInfo.name 可能为 undefined，使用 names 数组兼容
          const info = (assetInfo.names && assetInfo.names[0]) || assetInfo.name || ''
          if (/\.(css)$/i.test(info)) {
            return 'assets/css/[name]-[hash][extname]'
          }
          if (/\.(png|jpe?g|gif|svg|webp|ico)$/i.test(info)) {
            return 'assets/images/[name]-[hash][extname]'
          }
          if (/\.(woff2?|eot|ttf|otf)$/i.test(info)) {
            return 'assets/fonts/[name]-[hash][extname]'
          }
          return 'assets/[name]-[hash][extname]'
        },
      },
    },
    // 压缩配置
    minify: 'terser',
    terserOptions: {
      compress: {
        drop_console: true,
        drop_debugger: true,
      },
      format: {
        comments: false,
      },
    },
    // 小于此阈值的资源将内联为 base64
    assetsInlineLimit: 4096,
    // 触发警告的 chunk 大小（KB）
    chunkSizeWarningLimit: 500,
  },
  // 路径别名，简化模块导入（使用 path.resolve 兼容跨平台）
  resolve: {
    alias: {
      '@': path.resolve(__dirname, './src'),
      '@components': path.resolve(__dirname, './src/components'),
      '@services': path.resolve(__dirname, './src/services'),
      '@stores': path.resolve(__dirname, './src/stores'),
      '@types': path.resolve(__dirname, './src/types'),
    },
  },
  // 优化依赖预构建，加快冷启动；懒加载路由的重依赖一并声明，避免开发时首次进入页面触发二次预构建刷新
  optimizeDeps: {
    include: [
      'react',
      'react-dom',
      'react-router-dom',
      'antd',
      '@ant-design/icons',
      '@tanstack/react-query',
      'axios',
      'zustand',
      'react-markdown',
      'remark-gfm',
      'react-force-graph-2d',
    ],
  },
  }
})
