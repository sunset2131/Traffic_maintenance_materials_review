/**
 * 纳管工作量计算模型（OS 纳管 & 中间件纳管）
 * 严格遵循原始 Excel 测算表公式与结构，支持自定义参数实时重算。
 */

export const DEFAULT_OS_HOST_COUNT = 100

// 系统数量固定为 1，不再提供前端自定义输入
export const FIXED_MIDDLEWARE_SYSTEM_COUNT = 1

// 中间件 A/B/C 级系统系数 G 为固定参数，前端改为单选下拉筛选（只会存在其中一个等级）
export const MIDDLEWARE_GRADE_OPTIONS = Object.freeze([
  Object.freeze({ value: 'A', label: 'A级', factor: 1.4 }),
  Object.freeze({ value: 'B', label: 'B级', factor: 1 }),
  Object.freeze({ value: 'C', label: 'C级', factor: 0.8 }),
])

export const MIDDLEWARE_GRADE_FACTORS = Object.freeze({
  A: 1.4,
  B: 1,
  C: 0.8,
  factorA: 1.4,
  factorB: 1,
  factorC: 0.8,
})

export const DEFAULT_MIDDLEWARE_PARAMS = Object.freeze({
  grade: 'A',
  middlewareCount: 12,
  monthlyProjects: 3,
  protectionInvolvesInternet: false,
})

export function normalizeMiddlewareGrade(grade) {
  if (grade === 'A' || grade === 'B' || grade === 'C') return grade
  return DEFAULT_MIDDLEWARE_PARAMS.grade
}

export function getMiddlewareGradeOption(grade) {
  const normalized = normalizeMiddlewareGrade(grade)
  return MIDDLEWARE_GRADE_OPTIONS.find((item) => item.value === normalized) || MIDDLEWARE_GRADE_OPTIONS[0]
}

export function toSafeNumber(value) {
  if (value === '' || value === null || value === undefined) return 0
  const parsed = Number(value)
  if (!Number.isFinite(parsed) || parsed < 0) return 0
  return parsed
}

export function roundWorkload(value) {
  const safe = toSafeNumber(value)
  return Number(safe.toFixed(4))
}

export function formatWorkload(value) {
  return String(roundWorkload(value))
}

export function formatFactor(value) {
  const safe = roundWorkload(value)
  return Number.isInteger(safe) ? safe.toFixed(1) : String(safe)
}

export function getWorkloadTrend(current, baseline) {
  if (baseline === null || baseline === undefined) {
    return { direction: 'none', delta: 0 }
  }
  const diff = Number((roundWorkload(current) - roundWorkload(baseline)).toFixed(4))
  if (diff > 0) return { direction: 'up', delta: diff }
  if (diff < 0) return { direction: 'down', delta: Math.abs(diff) }
  return { direction: 'none', delta: 0 }
}

// 对应《维护工作汇总情况-100台内》工作表（A2 为主机数 X）
const OS_WORKLOAD_DEFINITIONS = [
  {
    category: '自动化与脚本编写',
    categorySpan: 1,
    name: '脚本编写',
    content: '编写 Shell 脚本或使用自动化工具来实现系统管理任务的自动化，提高工作效率，减少人工操作失误.',
    frequency: '1次/年',
    formulaDesc: '目前OS自动任务为2个，每个自动化任务10人天',
    compute: () => 20,
  },
  {
    category: '系统监控',
    categorySpan: 1,
    name: '资源监控及告警处理',
    content: '实时监控服务器的 CPU、内存、磁盘 I/O、网络带宽等资源的使用情况，及时发现资源瓶颈和异常占用并进行处理。',
    frequency: '每天',
    formulaDesc: '按总主机25%计算，每台主机每天0.3人天',
    compute: (x) => x * 0.3 * 4 * 0.25,
  },
  {
    category: '性能优化',
    categorySpan: 1,
    name: '性能调优',
    content: '根据监控数据，对系统参数、内核参数等进行调整优化，以提升系统性能，如调整内存分配策略、优化磁盘调度算法等.',
    frequency: '1次/季度',
    formulaDesc: '每台主机每次0.1人天',
    compute: (x) => x * 0.1 * 4,
  },
  {
    category: '安全管理',
    categorySpan: 4,
    name: '用户与权限管理',
    content: '创建和管理系统用户账号，分配合理的权限，刪除无效用戶，确保系统的安全性和用户的正常访问.',
    frequency: '1次/季度',
    formulaDesc: '每台主机每次0.1人天',
    compute: (x) => x * 0.1 * 4,
  },
  {
    category: null,
    categorySpan: 0,
    name: '防火墙配置',
    content: '设置和管理防火墙规则，限制不必要的网络访问，防止外部攻击和数据泄露.',
    frequency: '1次/季度',
    formulaDesc: '每台主机每次0.1人天',
    compute: (x) => x * 0.1 * 4,
  },
  {
    category: null,
    categorySpan: 0,
    name: '安全审计',
    content: '根据审计要求，定期审查系统日志，检查是否存在异常登录、非法操作等安全事件，及时发现和处理安全隐患.',
    frequency: '1次/季度',
    formulaDesc: '每台主机每次0.1人天',
    compute: (x) => x * 0.1 * 4,
  },
  {
    category: null,
    categorySpan: 0,
    name: '安全漏洞修复',
    content: '1.制定计划、方案；\n2.协调业务侧评估方案影响；\n3.执行安全漏洞修复\n4.完成修复跟踪或回退',
    frequency: '1次/季度',
    formulaDesc: '每台主机每次1.2人天',
    compute: (x) => x * 1.2 * 4,
  },
  {
    category: '系统维护',
    categorySpan: 2,
    name: '系统备份与恢复',
    content: '制定备份策略，定期对系统数据和配置文件进行备份，并确保备份数据的完整性和可恢复性，以应对可能出现的灾难恢复场景.',
    frequency: '1次/季度',
    formulaDesc: '每台主机每次0.1人天',
    compute: (x) => x * 0.1 * 4,
  },
  {
    category: null,
    categorySpan: 0,
    name: '故障排查与修复',
    content: '及时响应和处理系统故障，通过查看日志、分析监控数据等方式，快速定位和解决问题，确保系统的稳定运行.',
    frequency: '4次/月',
    formulaDesc: '每月按总主机10%计算，每台主机每次0.2人天',
    compute: (x) => x * 0.2 * 0.1 * 4 * 12,
  },
  {
    category: '存储管理',
    categorySpan: 3,
    name: '磁盘管理',
    content: '对服务器的磁盘进行管理，包括磁盘分区、格式化、挂载等操作，合理分配磁盘空间，确保数据的存储需求.',
    frequency: '1次/年',
    formulaDesc: '每台主机每次0.1人天',
    compute: (x) => x * 0.1,
  },
  {
    category: null,
    categorySpan: 0,
    name: '存储资源分配',
    content: '根据业务需求，为不同的应用和用户分配存储资源，确保存储资源的合理利用.',
    frequency: '1次/季度',
    formulaDesc: '每台主机每次0.1人天',
    compute: (x) => x * 0.1 * 4,
  },
  {
    category: null,
    categorySpan: 0,
    name: '存储优化',
    content: '监控存储设备的使用情况，如磁盘空间、I/O 性能等，及时发现存储问题并进行优化，如调整存储策略、增加存储设备等.',
    frequency: '1次/季度',
    formulaDesc: '每台主机每次0.1人天',
    compute: (x) => x * 0.1 * 4,
  },
  {
    category: '资源管理',
    categorySpan: 2,
    name: '资源申请',
    content: '评估资源不足的系统，预计未来资源使用量，预先启动资源申请流程',
    frequency: '1次/季度',
    formulaDesc: '按总主机10%计算，每台主机每次0.2人天',
    compute: (x) => x * 0.1 * 0.2 * 4,
  },
  {
    category: null,
    categorySpan: 0,
    name: '资源分配',
    content: '按需要分配硬件资源，回收利旧主机资源，合理分配现有资源',
    frequency: '1次/季度',
    formulaDesc: '按总主机5%计算，每台主机每次0.2人天',
    // 严格按原 Excel 公式 =A2*0.1*0.2*4 计算
    compute: (x) => x * 0.1 * 0.2 * 4,
  },
]

export function calculateOsWorkload(hostCount) {
  const x = toSafeNumber(hostCount)
  const rows = OS_WORKLOAD_DEFINITIONS.map((item) => ({
    category: item.category,
    categorySpan: item.categorySpan,
    name: item.name,
    content: item.content,
    frequency: item.frequency,
    formulaDesc: item.formulaDesc,
    workload: roundWorkload(item.compute(x)),
  }))
  const total = roundWorkload(rows.reduce((sum, row) => sum + row.workload, 0))
  return { hostCount: x, rows, total }
}

function byMiddlewareGrade(daysForCount) {
  return (p) => {
    const gradeA = daysForCount(p.countA) * p.factorA
    const gradeB = daysForCount(p.countB) * p.factorB
    const gradeC = daysForCount(p.countC) * p.factorC
    return { gradeA, gradeB, gradeC, summary: gradeA + gradeB + gradeC }
  }
}

function perMiddlewareGrade(multiplier) {
  return byMiddlewareGrade(count => count * multiplier)
}

function scriptAdaptationTiers(count) {
  const tiers = [{ count: Math.min(count, 100), rate: 0.5 }]
  if (count > 100) tiers.push({ count: count - 100, rate: 0.2 })
  return tiers
}

function scriptAdaptationExpression(count, factor, result) {
  const terms = scriptAdaptationTiers(count).map(tier => `${formatWorkload(tier.count)} × ${tier.rate}`)
  const base = terms.length > 1 ? `(${terms.join(' + ')})` : terms[0]
  return `${base} × ${formatFactor(factor)} = ${formatWorkload(result)} 人天`
}

// 对应《维护工作汇总情况-中间件》工作表
const MIDDLEWARE_WORKLOAD_DEFINITIONS = [
  {
    category: '自动化与脚本编写',
    categorySpan: 1,
    name: '脚本编写与适配',
    content: '编写并持续适配巡检、自愈、变更、空间清理和启停五类中间件运维脚本。',
    frequency: '1次/年',
    formulaDesc: '前 100 套每套 0.5 人天，超出部分每套 0.2 人天。',
    note: '',
    compute: byMiddlewareGrade(count =>
      scriptAdaptationTiers(count).reduce((sum, tier) => sum + tier.count * tier.rate, 0),
    ),
    expression: scriptAdaptationExpression,
  },
  {
    category: '系统监控',
    categorySpan: 2,
    name: '资源与运行状态监控',
    content: '对中间件实例的CPU、内存、连接数、端口与进程存活等资源及运行状态进行监控，及时发现并处置告警，保障持续可用。',
    frequency: '1次/年',
    formulaDesc: '按全部中间件计算，每个每次0.2人天：Y×0.2×1',
    note: '',
    compute: perMiddlewareGrade(0.2 * 1),
  },
  {
    category: null,
    categorySpan: 0,
    name: '性能指标采集与分析',
    content: '采集中间件关键性能指标（吞吐量、响应时间、命中率、队列长度等），对重点中间件进行分析与趋势预判。',
    frequency: '2次/年',
    formulaDesc: '按25%重点中间件计算，每个每次0.2人天：Y×0.2×2×0.25',
    note: '',
    compute: perMiddlewareGrade(0.2 * 2 * 0.25),
  },
  {
    category: '性能优化',
    categorySpan: 1,
    name: '参数调优',
    content: '结合业务负载对中间件配置参数进行定期调优，提升处理能力与稳定性。',
    frequency: '1次/季度',
    formulaDesc: '按 25% 的中间件计算，每套每次 0.1 人天，每年 4 次，乘等级系数 G。',
    note: '',
    compute: perMiddlewareGrade(0.1 * 4 * 0.25),
  },
  {
    category: '安全管理',
    categorySpan: 4,
    name: '账号与权限管理',
    content: '中间件账号的申请、变更、复核与回收，落实最小权限与定期审计。',
    frequency: '1次/季度',
    formulaDesc: '每套每次 0.02 人天，每年 4 次，乘等级系数 G。',
    note: '',
    compute: perMiddlewareGrade(0.02 * 4),
  },
  {
    category: null,
    categorySpan: 0,
    name: '配置基线核查',
    content: '核查中间件安全配置基线（版本、口令、加密、访问控制等），输出报告并推动整改。',
    frequency: '1次/季度',
    formulaDesc: '按全部中间件计算，每个每次0.1人天：Y×0.1×4',
    note: '',
    compute: perMiddlewareGrade(0.1 * 4),
  },
  {
    category: null,
    categorySpan: 0,
    name: '安全漏洞修复',
    content: '跟踪中间件CVE与厂商公告，评估影响面并实施补丁升级与漏洞修复。',
    frequency: '1次/季度',
    formulaDesc: '每套每次 0.1 人天，每年 4 次，乘等级系数 G。',
    note: '',
    compute: perMiddlewareGrade(0.1 * 4),
  },
  {
    category: null,
    categorySpan: 0,
    name: '专项保障',
    content: '重大活动与关键时段的专项保障。',
    frequency: '5次/年',
    formulaDesc: '涉及互联网时计 100 人天（每年 5 次，每次 10 天，每天 2 人），不涉及时计 0 人天。',
    note: '全年只计一次总量，不受等级和数量影响',
    compute: (p) => {
      const value = p.protectionInvolvesInternet ? 100 : 0
      return { gradeA: value, gradeB: value, gradeC: value, summary: value }
    },
  },
  {
    category: '系统维护',
    categorySpan: 2,
    name: '备份与恢复',
    content: '制定并维护中间件配置与数据备份策略，定期执行恢复验证与演练。',
    frequency: '1次/年',
    formulaDesc: '按全部中间件计算，每个每次0.08人天：Y×0.08',
    note: '',
    compute: perMiddlewareGrade(0.08),
  },
  {
    category: null,
    categorySpan: 0,
    name: '故障排查与修复',
    content: '对中间件历史已知故障、常见故障及疑难故障进行定位、处置与根因分析。',
    frequency: '4次/月',
    formulaDesc: '按10%中间件每月4次、每个每次0.11人天：Y×0.11×48×0.1',
    note: '',
    compute: perMiddlewareGrade(0.11 * 48 * 0.1),
  },
  {
    category: '版本管理',
    categorySpan: 2,
    name: '中间件配置变更管理',
    content: '中间件配置变更的申请、评审、实施、记录与回退，确保变更可追溯。',
    frequency: '1次/季度',
    formulaDesc: '按全部中间件计算，每个每次0.05人天：Y×0.05×4',
    note: '',
    compute: perMiddlewareGrade(0.05 * 4),
  },
  {
    category: null,
    categorySpan: 0,
    name: '版本升级',
    content: '配合应用版本上线、验证与回退预案准备。',
    frequency: '按每月工程数量',
    formulaDesc: '每月工程数量 × 5 人天/次 × 12 个月',
    note: '只取一个类型的工作量',
    compute: (p) => {
      const value = p.monthlyProjects * 5 * 12
      return { gradeA: value, gradeB: value, gradeC: value, summary: value }
    },
  },
  {
    category: '容量管理',
    categorySpan: 2,
    name: '容量规划与优化',
    content: '出具中间件容量与性能分析，推动扩容、资源回收与结构优化。',
    frequency: '1次/季度',
    formulaDesc: '按全部中间件计算，每个每次0.02人天：Y×0.02×4',
    note: '',
    compute: perMiddlewareGrade(0.02 * 4),
  },
  {
    category: null,
    categorySpan: 0,
    name: '日志巡检与分析',
    content: '中间件运行日志的日常巡检、关键日志分析与问题跟进闭环。',
    frequency: '1次/季度',
    formulaDesc: '按全部中间件计算，每个每次0.05人天：Y×0.05×4',
    note: '',
    compute: perMiddlewareGrade(0.05 * 4),
  },
  {
    category: '应急保障',
    categorySpan: 1,
    name: '应急演练',
    content: '组织中间件应急演练。',
    frequency: '6次/年',
    formulaDesc: '系统数量 × 1 人天/次 × 6 次/年',
    note: '只取一个类型的工作量',
    compute: (p) => {
      const value = p.systemCount * 1 * 6
      return { gradeA: value, gradeB: value, gradeC: value, summary: value }
    },
  },
]

export function calculateMiddlewareWorkload(rawParams) {
  const gradeOption = getMiddlewareGradeOption(rawParams?.grade)
  const grade = gradeOption.value
  const middlewareCount = toSafeNumber(rawParams?.middlewareCount)
  const monthlyProjects = toSafeNumber(rawParams?.monthlyProjects)

  const params = {
    grade,
    middlewareCount,
    countA: grade === 'A' ? middlewareCount : 0,
    countB: grade === 'B' ? middlewareCount : 0,
    countC: grade === 'C' ? middlewareCount : 0,
    factorA: MIDDLEWARE_GRADE_FACTORS.A,
    factorB: MIDDLEWARE_GRADE_FACTORS.B,
    factorC: MIDDLEWARE_GRADE_FACTORS.C,
    monthlyProjects,
    protectionInvolvesInternet: rawParams?.protectionInvolvesInternet ?? DEFAULT_MIDDLEWARE_PARAMS.protectionInvolvesInternet,
    systemCount: FIXED_MIDDLEWARE_SYSTEM_COUNT,
  }

  let gradeTotal = 0
  let summaryTotal = 0

  const rows = MIDDLEWARE_WORKLOAD_DEFINITIONS.map((item) => {
    const computed = item.compute(params)
    const rawGradeValue = grade === 'A'
      ? computed.gradeA
      : grade === 'B'
        ? computed.gradeB
        : computed.gradeC
    const gradeValue = roundWorkload(rawGradeValue)
    const summary = roundWorkload(computed.summary)
    gradeTotal += rawGradeValue
    summaryTotal += computed.summary
    return {
      category: item.category,
      categorySpan: item.categorySpan,
      name: item.name,
      content: item.content,
      frequency: item.frequency,
      formulaDesc: item.formulaDesc,
      expression: item.expression?.(middlewareCount, gradeOption.factor, summary),
      note: item.note,
      gradeValue,
      summary,
    }
  })

  return {
    params,
    grade,
    gradeLabel: gradeOption.label,
    gradeFactor: gradeOption.factor,
    totalCount: roundWorkload(middlewareCount),
    rows,
    totals: {
      grade: roundWorkload(gradeTotal),
      summary: roundWorkload(summaryTotal),
    },
  }
}
