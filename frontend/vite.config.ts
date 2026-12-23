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
    // 仅在 mode === 'analyze' 时启用包体积分析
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
        // 手动分块策略：按功能域与生态拆分大型依赖，兼顾首屏并行加载、长期缓存与避免 Rollup 循环分包警告
        manualChunks(id) {
          const normalizedId = id.replace(/\\/g, '/')
          if (!normalizedId.includes('/node_modules/')) return
          // 图谱可视化（含整个d3家族，懒加载）
          if (
            normalizedId.includes('/node_modules/react-force-graph') ||
            normalizedId.includes('/node_modules/force-graph') ||
            normalizedId.includes('/node_modules/d3-')
          ) {
            return 'graph-viz'
          }
          // Markdown渲染链（懒加载）
          if (
            normalizedId.includes('/node_modules/react-markdown') ||
            normalizedId.includes('/node_modules/remark') ||
            normalizedId.includes('/node_modules/micromark') ||
            normalizedId.includes('/node_modules/mdast') ||
            normalizedId.includes('/node_modules/hast') ||
            normalizedId.includes('/node_modules/unified') ||
            normalizedId.includes('/node_modules/unist') ||
            normalizedId.includes('/node_modules/vfile')
          ) {
            return 'markdown'
          }
          // Ant Design 图标 SVG 定义（纯叶子模块，无循环依赖）
          if (normalizedId.includes('/node_modules/@ant-design/icons-svg/')) {
            return 'antd-icons-svg'
          }
          // CSS-in-JS 样式引擎（无反向依赖 antd）
          if (
            normalizedId.includes('/node_modules/@ant-design/cssinjs') ||
            normalizedId.includes('/node_modules/@ant-design/fast-color') ||
            normalizedId.includes('/node_modules/@emotion/') ||
            normalizedId.includes('/node_modules/stylis/')
          ) {
            return 'css-engine'
          }
          // 数据请求与状态管理（纯独立依赖层）
          if (
            normalizedId.includes('/node_modules/@tanstack/') ||
            normalizedId.includes('/node_modules/axios/') ||
            normalizedId.includes('/node_modules/zustand/')
          ) {
            return 'data-layer'
          }
          // React 生态核心库
          if (
            normalizedId.includes('/node_modules/react/') ||
            normalizedId.includes('/node_modules/react-dom/') ||
            normalizedId.includes('/node_modules/react-router') ||
            normalizedId.includes('/node_modules/scheduler/')
          ) {
            return 'react-core'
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
        // 保留 console.error 以便生产环境 ErrorBoundary/异常上报可见
        pure_funcs: ['console.log', 'console.debug', 'console.info'],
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
