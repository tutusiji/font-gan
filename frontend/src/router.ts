import { createRouter, createWebHistory } from 'vue-router'

const router = createRouter({
  history: createWebHistory(),
  scrollBehavior(to, _from, savedPosition) {
    if (savedPosition) return savedPosition
    if (to.hash) return { el: to.hash }
    return { top: 0 }
  },
  routes: [
    {
      path: '/',
      name: 'Home',
      component: () => import('./views/Home.vue'),
    },
    {
      path: '/cases/:caseId',
      name: 'CaseDetail',
      component: () => import('./views/CaseDetail.vue'),
    },
    {
      path: '/project/:id/upload',
      name: 'Upload',
      component: () => import('./views/Upload.vue'),
    },
    {
      path: '/project/:id/characters',
      name: 'Characters',
      component: () => import('./views/Characters.vue'),
    },
    {
      path: '/project/:id/preview',
      name: 'Preview',
      component: () => import('./views/Preview.vue'),
    },
    {
      path: '/project/:id/download',
      name: 'Download',
      component: () => import('./views/Download.vue'),
    },
  ],
})

export default router
