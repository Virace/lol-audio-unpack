import type { Theme } from 'vitepress'
import { inBrowser } from 'vitepress'
import DefaultTheme from 'vitepress/theme'
import { h } from 'vue'
import ReleaseInfo from './ReleaseInfo.vue'
import Screenshots from './Screenshots.vue'
import Versions from './Versions.vue'
import Benchmarks from './Benchmarks.vue'
import './custom.css'
import './home.css'

/** 页面切换时淡入首页或正文；页内锚点跳转保持原有滚动行为。 */
function animatePage() {
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches ||
    (CSS.supports('selector(:active-view-transition)') &&
      document.documentElement.matches(':active-view-transition'))) return
  document.querySelector<HTMLElement>('.VPDoc .content-container, .VPHome, .NotFound')?.animate(
    [{ opacity: 0.35, transform: 'translateY(6px)' }, { opacity: 1, transform: 'none' }],
    { duration: 300, easing: 'cubic-bezier(0.22, 1, 0.36, 1)' },
  )
}

export default {
  extends: DefaultTheme,
  Layout: () => h(DefaultTheme.Layout, null, {
    'nav-bar-content-before': () => h(Versions),
    'home-hero-image': () => h(Screenshots),
    'home-hero-after': () => h(Benchmarks),
    'home-hero-actions-after': () => h(ReleaseInfo),
  }),
  enhanceApp({ router }) {
    if (!inBrowser) return
    let currentPath = window.location.pathname
    router.onAfterRouteChange = (href) => {
      const nextPath = new URL(href, window.location.origin).pathname
      if (nextPath === currentPath) return
      currentPath = nextPath
      requestAnimationFrame(animatePage)
    }
  },
} satisfies Theme
