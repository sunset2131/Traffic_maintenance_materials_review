import { VxeUI } from '@vxe-ui/core'
import zhCN from 'vxe-table/es/locale/lang/zh-CN.js'
// 主题变量（固定列遮罩、字体颜色等）定义在 index.css 中，只引入 table/style.css 会缺失这些变量，
// 表现为固定列背景透明、下层滚动内容透出。
import 'vxe-table/es/index.css'

// 按需引入不会执行 vxe-table 的全量安装入口，语言包需要在这里显式装一次，
// 否则 loading/空数据等内置文案会报“语言包未安装”。
VxeUI.setI18n('zh-CN', zhCN)
VxeUI.setLanguage('zh-CN')
