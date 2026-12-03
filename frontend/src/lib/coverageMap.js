import { reactive } from 'vue'

export const COVERAGE_MAP_STORAGE_KEY = 'handover.coverageCheckMap.v1'

// 20 类固定材料覆盖文档名（与 backend/pipeline/report_builder.py COVERAGE_RULES 对齐）
export const COVERAGE_DOC_NAMES = [
  '干系人联系列表',
  '相关管理办法',
  '服务清单',
  '用户操作手册',
  '常见问题 FAQ',
  '与其他系统接口资料',
  '系统监控策略表',
  '系统拓扑图',
  '维护手册',
  '系统集成方案',
  '系统架构功能介绍',
  '系统详细设计书',
  '日志说明文档',
  '历史故障处理报告',
  '应急演练报告',
  '安全检查报告',
  '人员信息列表',
  '业务资产清单',
  '性能测试报告',
  '后台管理账号',
]

// 各规则族检查项清单（与 backend/rules.json check_items 对齐）
export const DOMAIN_CHECK_ITEMS = {
  BM: [
    '统一服务台',
    '监控服务',
    '巡检服务',
    '系统故障处理服务',
    '业务连续性保障服务',
    '安全加固服务',
    '工程管理',
    '资产配置管理',
    '资源容量管理',
    '后台账号管理',
  ],
  S: [
    '监控服务',
    '系统故障处理服务',
    '业务连续性保障服务',
    '工程管理',
    '资产配置管理',
    '后台账号管理',
  ],
  OS: [
    '交维设备清单',
    '安全评估',
    '主机镜像配置',
    '高可用演练',
    '故障记录',
    '监控交接',
    '备份策略',
    '集成方案',
    '网络策略审核',
    '日志保留',
    '后台账号',
  ],
}

export const COVERAGE_DOMAIN_TABS = [
  { key: 'BM', label: 'B / M 域' },
  { key: 'S', label: 'S 域' },
  { key: 'OS', label: 'OS 纳管 (S-OS)' },
]

// 经核对 rules.json 字段关系后的初始默认映射（无明确对应项保持空字符串，静态展示）
export const DEFAULT_COVERAGE_CHECK_MAP = {
  BM: {
    干系人联系列表: '统一服务台',
    与其他系统接口资料: '统一服务台',
    系统监控策略表: '监控服务',
    系统拓扑图: '系统故障处理服务',
    维护手册: '系统故障处理服务',
    系统架构功能介绍: '系统故障处理服务',
    历史故障处理报告: '系统故障处理服务',
    应急演练报告: '业务连续性保障服务',
    安全检查报告: '安全加固服务',
    人员信息列表: '工程管理',
    业务资产清单: '资产配置管理',
    性能测试报告: '资源容量管理',
    后台管理账号: '后台账号管理',
  },
  S: {
    系统监控策略表: '监控服务',
    与其他系统接口资料: '系统故障处理服务',
    系统拓扑图: '系统故障处理服务',
    维护手册: '系统故障处理服务',
    系统架构功能介绍: '系统故障处理服务',
    历史故障处理报告: '系统故障处理服务',
    应急演练报告: '业务连续性保障服务',
    干系人联系列表: '工程管理',
    人员信息列表: '工程管理',
    业务资产清单: '资产配置管理',
    后台管理账号: '后台账号管理',
  },
  OS: {
    业务资产清单: '交维设备清单',
    安全检查报告: '安全评估',
    应急演练报告: '高可用演练',
    历史故障处理报告: '故障记录',
    系统监控策略表: '监控交接',
    系统集成方案: '集成方案',
    日志说明文档: '日志保留',
    后台管理账号: '后台账号',
  },
}

function cloneDefaultMap() {
  return {
    BM: { ...DEFAULT_COVERAGE_CHECK_MAP.BM },
    S: { ...DEFAULT_COVERAGE_CHECK_MAP.S },
    OS: { ...DEFAULT_COVERAGE_CHECK_MAP.OS },
  }
}

function readStoredMap() {
  const base = cloneDefaultMap()
  try {
    const raw = window.localStorage.getItem(COVERAGE_MAP_STORAGE_KEY)
    if (!raw) return base
    const parsed = JSON.parse(raw)
    if (!parsed || typeof parsed !== 'object') return base
    for (const family of ['BM', 'S', 'OS']) {
      if (parsed[family] && typeof parsed[family] === 'object') {
        const allowed = new Set(DOMAIN_CHECK_ITEMS[family])
        const merged = { ...base[family] }
        for (const docName of COVERAGE_DOC_NAMES) {
          if (Object.hasOwn(parsed[family], docName)) {
            const val = String(parsed[family][docName] || '').trim()
            merged[docName] = allowed.has(val) ? val : ''
          }
        }
        base[family] = merged
      }
    }
  } catch {
    return base
  }
  return base
}

function persistMap(state) {
  try {
    window.localStorage.setItem(COVERAGE_MAP_STORAGE_KEY, JSON.stringify({
      BM: state.BM,
      S: state.S,
      OS: state.OS,
    }))
  } catch {
    // 隐私模式或存储配额受限时保持内存生效
  }
}

const coverageMapState = reactive(readStoredMap())

export function resolveCoverageRuleFamily(value) {
  const text = String(value || '').trim().toUpperCase()
  if (text === 'OS' || text === 'S-OS' || text === 'S_OS') return 'OS'
  if (text === 'S') return 'S'
  return 'BM'
}

export function getCoverageCheckMap() {
  return coverageMapState
}

export function resolveMappedCheckItem(familyOrDomain, docName, availableCheckNames = null) {
  const family = resolveCoverageRuleFamily(familyOrDomain)
  const target = coverageMapState[family]?.[docName] || ''
  if (!target) return ''
  if (Array.isArray(availableCheckNames) && availableCheckNames.length) {
    return availableCheckNames.includes(target) ? target : ''
  }
  return target
}

export function setCoverageMapping(family, docName, checkItemName) {
  const key = resolveCoverageRuleFamily(family)
  const allowed = new Set(DOMAIN_CHECK_ITEMS[key])
  const cleaned = allowed.has(checkItemName) ? checkItemName : ''
  coverageMapState[key] = {
    ...coverageMapState[key],
    [docName]: cleaned,
  }
  persistMap(coverageMapState)
}

export function resetCoverageMapping(family = null) {
  if (family) {
    const key = resolveCoverageRuleFamily(family)
    coverageMapState[key] = { ...DEFAULT_COVERAGE_CHECK_MAP[key] }
    persistMap(coverageMapState)
    return
  }
  const fresh = cloneDefaultMap()
  coverageMapState.BM = fresh.BM
  coverageMapState.S = fresh.S
  coverageMapState.OS = fresh.OS
  try {
    window.localStorage.removeItem(COVERAGE_MAP_STORAGE_KEY)
  } catch {
    // ignore
  }
}

export function isCoverageMapCustomized(family = null) {
  const families = family ? [resolveCoverageRuleFamily(family)] : ['BM', 'S', 'OS']
  return families.some((key) => COVERAGE_DOC_NAMES.some((docName) => {
    const current = coverageMapState[key]?.[docName] || ''
    const fallback = DEFAULT_COVERAGE_CHECK_MAP[key]?.[docName] || ''
    return current !== fallback
  }))
}
