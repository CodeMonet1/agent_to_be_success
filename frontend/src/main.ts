import { createApp } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import App from './App.vue'
import LessonPage from './LessonPage.vue'
import RoadmapPage from './RoadmapPage.vue'
import './style.css'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', redirect: '/lessons/L01' },
    { path: '/lessons/:id', component: LessonPage },
    { path: '/roadmap', component: RoadmapPage },
    { path: '/:pathMatch(.*)*', redirect: '/roadmap' },
  ],
  scrollBehavior: () => ({ top: 0 }),
})

createApp(App).use(router).mount('#app')
