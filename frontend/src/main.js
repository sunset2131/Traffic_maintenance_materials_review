import { createApp } from 'vue'
import AuthGate from './components/auth/AuthGate.vue'
import 'charts.css/dist/charts.css'
import './style.css'

const app = createApp(AuthGate)
app.mount('#app')
