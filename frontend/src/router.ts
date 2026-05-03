import { createRouter, createWebHistory } from 'vue-router'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/',
      name: 'Home',
      component: () => import('./views/Home.vue'),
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
