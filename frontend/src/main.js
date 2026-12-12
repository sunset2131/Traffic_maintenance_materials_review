// 必须第一个导入：在任何请求发出前清除网址里的 GOC 凭证参数，并设置 no-referrer。
import './auth/entryToken.js'
import { createApp } from 'vue'
import AuthGate from './components/auth/AuthGate.vue'
import 'charts.css/dist/charts.css'
import './style.css'

const app = createApp(AuthGate)
app.mount('#app')
