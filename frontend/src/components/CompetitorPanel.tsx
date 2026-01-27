import { useRef, useEffect, useState } from 'react'

interface AgentInfo {
  name: string
  prompt: string
  explanation: string
  reasoning: string
  iteration: number
  createdAt: string
}

interface CompetitorState {
  name: string
  modelId: string
  status: 'pending' | 'running' | 'completed' | 'failed'
  reasoning: string
  codeBlocks: Array<{ language: string; code: string }>
  agents: AgentInfo[]
  score: number | null
  accuracy: number | null
  iterations: number
  startTime: number | null
  elapsedTime: number
  cpuUsage: number
  gpuUsage: number | null
  peakCpu: number
  peakGpu: number | null
  vramUsage: number | null
  peakVram: number | null
}

interface Props {
  competitor: CompetitorState
  isWinner: boolean
  side: 'left' | 'right'
  totalCompetitors?: number
}

function StatusBadge({ status }: { status: CompetitorState['status'] }) {
  const config = {
    pending: { bg: 'bg-gray-500/20', text: 'text-gray-400', label: 'Pending' },
    running: { bg: 'bg-blue-500/20', text: 'text-blue-400', label: 'Running' },
    completed: { bg: 'bg-green-500/20', text: 'text-green-400', label: 'Completed' },
    failed: { bg: 'bg-red-500/20', text: 'text-red-400', label: 'Failed' },
  }

  const { bg, text, label } = config[status]

  return (
    <span className={`px-3 py-1 rounded-full text-xs font-medium ${bg} ${text}`}>
      {status === 'running' && (
        <span className="inline-block w-2 h-2 rounded-full bg-blue-400 animate-pulse mr-2" />
      )}
      {label}
    </span>
  )
}

function formatTime(seconds: number): string {
  const mins = Math.floor(seconds / 60)
  const secs = Math.floor(seconds % 60)
  const ms = Math.floor((seconds % 1) * 10)
  return `${mins.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}.${ms}`
}

function formatTimestamp(isoString: string): string {
  try {
    const date = new Date(isoString)
    return date.toLocaleTimeString('en-US', {
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hour12: false,
    })
  } catch {
    return ''
  }
}

function getUsageColor(percent: number): string {
  if (percent < 50) return 'text-green-400'
  if (percent < 80) return 'text-yellow-400'
  return 'text-red-400'
}

function UsageIndicator({ label, value, peak }: { label: string; value: number | null; peak?: number | null }) {
  if (value === null) return null

  const color = getUsageColor(value)
  const peakColor = peak !== null && peak !== undefined ? getUsageColor(peak) : ''

  return (
    <div className="flex items-center gap-1">
      <span className="text-gray-400">{label}: </span>
      <span className={`font-mono ${color}`}>{value.toFixed(0)}%</span>
      {peak !== null && peak !== undefined && peak > 0 && (
        <span className={`text-xs ${peakColor} opacity-70`}>(pk:{peak.toFixed(0)}%)</span>
      )}
    </div>
  )
}

interface ReasoningSection {
  type: 'strategy' | 'agent_progress' | 'iteration' | 'analysis' | 'general'
  title: string
  content: string
  agentNum?: number
}

function parseReasoningSections(reasoning: string): ReasoningSection[] {
  const sections: ReasoningSection[] = []
  if (!reasoning.trim()) return sections

  // Split by common section markers or double newlines
  const lines = reasoning.split('\n')
  let currentSection: ReasoningSection | null = null
  let currentContent: string[] = []

  const flushSection = () => {
    if (currentSection && currentContent.length > 0) {
      currentSection.content = currentContent.join('\n').trim()
      if (currentSection.content) {
        sections.push(currentSection)
      }
    }
    currentContent = []
  }

  for (const line of lines) {
    const lowerLine = line.toLowerCase().trim()

    // Detect strategy/planning sections
    if (lowerLine.includes('strategy') || lowerLine.includes('plan') || lowerLine.includes('approach') ||
        lowerLine.match(/^(let me|i will|i need to|first,|my approach)/)) {
      if (!currentSection || currentSection.type !== 'strategy') {
        flushSection()
        currentSection = { type: 'strategy', title: 'ORCHESTRATOR THOUGHTS: STRATEGY', content: '' }
      }
      currentContent.push(line)
    }
    // Detect agent creation/completion
    else if (lowerLine.includes('agent') && (lowerLine.includes('creat') || lowerLine.includes('spawn') ||
             lowerLine.includes('complete') || lowerLine.includes('finish') || lowerLine.includes('done'))) {
      flushSection()
      const agentMatch = line.match(/agent\s*(\d+)/i)
      const agentNum = agentMatch ? parseInt(agentMatch[1]) : sections.filter(s => s.type === 'agent_progress').length + 1
      const isComplete = lowerLine.includes('complete') || lowerLine.includes('finish') || lowerLine.includes('done')
      currentSection = {
        type: 'agent_progress',
        title: `ORCHESTRATOR THOUGHTS: AGENT ${agentNum} ${isComplete ? 'COMPLETE' : 'CREATING'}`,
        content: '',
        agentNum
      }
      currentContent.push(line)
    }
    // Detect iteration markers
    else if (lowerLine.match(/iteration\s*\d+/i) || lowerLine.match(/^(step|phase)\s*\d+/i)) {
      flushSection()
      const iterMatch = line.match(/(?:iteration|step|phase)\s*(\d+)/i)
      const iterNum = iterMatch ? iterMatch[1] : '?'
      currentSection = { type: 'iteration', title: `ORCHESTRATOR THOUGHTS: ITERATION ${iterNum}`, content: '' }
      currentContent.push(line)
    }
    // Detect analysis/evaluation
    else if (lowerLine.includes('analyz') || lowerLine.includes('evaluat') || lowerLine.includes('result') ||
             lowerLine.includes('output') || lowerLine.includes('accuracy')) {
      if (!currentSection || currentSection.type !== 'analysis') {
        flushSection()
        currentSection = { type: 'analysis', title: 'ORCHESTRATOR THOUGHTS: ANALYSIS', content: '' }
      }
      currentContent.push(line)
    }
    // General content
    else {
      if (!currentSection) {
        currentSection = { type: 'general', title: 'ORCHESTRATOR THOUGHTS: PROCESSING', content: '' }
      }
      currentContent.push(line)
    }
  }

  flushSection()
  return sections
}

function ReasoningDisplay({ reasoning, isRunning }: { reasoning: string; isRunning: boolean }) {
  const sections = parseReasoningSections(reasoning)

  if (sections.length === 0) {
    return (
      <div className="whitespace-pre-wrap text-sm leading-relaxed text-gray-400">
        {reasoning}
        {isRunning && <span className="cursor-blink text-blue-400" />}
      </div>
    )
  }

  const getSectionStyle = (type: ReasoningSection['type']) => {
    switch (type) {
      case 'strategy':
        return { border: 'border-yellow-500/40', bg: 'bg-yellow-500/5', header: 'text-yellow-400', icon: '🎯' }
      case 'agent_progress':
        return { border: 'border-green-500/40', bg: 'bg-green-500/5', header: 'text-green-400', icon: '🤖' }
      case 'iteration':
        return { border: 'border-blue-500/40', bg: 'bg-blue-500/5', header: 'text-blue-400', icon: '🔄' }
      case 'analysis':
        return { border: 'border-purple-500/40', bg: 'bg-purple-500/5', header: 'text-purple-400', icon: '📊' }
      default:
        return { border: 'border-gray-600/40', bg: 'bg-gray-500/5', header: 'text-gray-400', icon: '💭' }
    }
  }

  return (
    <div className="space-y-4">
      {sections.map((section, index) => {
        const style = getSectionStyle(section.type)
        const isLast = index === sections.length - 1

        return (
          <div key={index} className={`border-l-2 ${style.border} ${style.bg} rounded-r-lg overflow-hidden`}>
            <div className={`px-3 py-2 ${style.header} font-bold text-xs uppercase tracking-wider flex items-center gap-2 border-b border-gray-700/30`}>
              <span>{style.icon}</span>
              {section.title}
            </div>
            <div className="px-3 py-2 text-sm text-gray-300 whitespace-pre-wrap leading-relaxed">
              {section.content}
              {isRunning && isLast && <span className="cursor-blink text-blue-400" />}
            </div>
          </div>
        )
      })}
    </div>
  )
}

function AgentCard({ agent, index }: { agent: AgentInfo; index: number }) {
  const [expanded, setExpanded] = useState(false)

  return (
    <div className="border border-[var(--border-color)] rounded-lg overflow-hidden">
      {/* Agent Header */}
      <div
        onClick={() => setExpanded(!expanded)}
        className="flex items-center justify-between px-4 py-3 bg-gradient-to-r from-green-500/10 to-emerald-500/10 cursor-pointer hover:from-green-500/20 hover:to-emerald-500/20 transition-colors"
      >
        <div className="flex items-center gap-3">
          <span className="text-green-400 text-lg">🤖</span>
          <div>
            <h4 className="font-semibold text-green-400">
              Agent {index}: {agent.name}
            </h4>
            <div className="flex items-center gap-3 text-xs text-gray-400">
              <span>Iteration {agent.iteration}</span>
              {agent.createdAt && (
                <>
                  <span className="text-gray-600">|</span>
                  <span className="text-cyan-400">
                    ⏱ {formatTimestamp(agent.createdAt)}
                  </span>
                </>
              )}
            </div>
          </div>
        </div>
        <span className="text-gray-400">
          {expanded ? '▼' : '▶'}
        </span>
      </div>

      {/* Agent Details (expanded) */}
      {expanded && (
        <div className="p-4 space-y-4 bg-[var(--bg-dark)]">
          {/* Prompt Given */}
          <div>
            <h5 className="text-sm font-semibold text-yellow-400 mb-2 flex items-center gap-2">
              <span>📝</span> Prompt Given to Agent
            </h5>
            <div className="bg-[#1e1e2e] rounded-lg p-3 border border-yellow-500/30">
              <pre className="text-xs text-gray-300 whitespace-pre-wrap font-mono">
                {agent.prompt || '(No prompt captured)'}
              </pre>
            </div>
          </div>

          {/* Prompt Explanation - Why this prompt? */}
          {agent.explanation && (
            <div>
              <h5 className="text-sm font-semibold text-purple-400 mb-2 flex items-center gap-2">
                <span>💡</span> Why This Prompt? (Orchestrator's Reasoning)
              </h5>
              <div className="bg-[#1e1e2e] rounded-lg p-3 border border-purple-500/30">
                <pre className="text-xs text-gray-300 whitespace-pre-wrap font-mono">
                  {agent.explanation}
                </pre>
              </div>
            </div>
          )}

          {/* Agent's Response */}
          {agent.reasoning && (
            <div>
              <h5 className="text-sm font-semibold text-blue-400 mb-2 flex items-center gap-2">
                <span>💭</span> Agent's Reasoning/Response
              </h5>
              <div className="bg-[#1e1e2e] rounded-lg p-3 border border-blue-500/30 max-h-64 overflow-y-auto">
                <pre className="text-xs text-gray-300 whitespace-pre-wrap font-mono">
                  {agent.reasoning}
                </pre>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

export default function CompetitorPanel({ competitor, isWinner, side, totalCompetitors = 2 }: Props) {
  const [activeTab, setActiveTab] = useState<'reasoning' | 'agents'>('reasoning')
  const reasoningRef = useRef<HTMLDivElement>(null)

  // Auto-scroll reasoning
  useEffect(() => {
    if (reasoningRef.current && competitor.status === 'running') {
      reasoningRef.current.scrollTop = reasoningRef.current.scrollHeight
    }
  }, [competitor.reasoning, competitor.status])

  const borderColor = isWinner
    ? 'border-yellow-500/50'
    : side === 'left'
    ? 'border-blue-500/30'
    : 'border-purple-500/30'

  const headerGradient = isWinner
    ? 'from-yellow-500/20 to-yellow-600/10'
    : side === 'left'
    ? 'from-blue-500/20 to-blue-600/10'
    : 'from-purple-500/20 to-purple-600/10'

  // Hide right border for last item in row (depends on grid layout)
  const hideRightBorder = totalCompetitors <= 2 ? side === 'right' : false

  return (
    <div className={`flex flex-col border-r ${hideRightBorder ? 'border-r-0' : ''} border-[var(--border-color)]`}>
      {/* Header */}
      <div className={`px-4 py-3 bg-gradient-to-r ${headerGradient} border-b ${borderColor}`}>
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            {isWinner && <span className="text-xl">🥇</span>}
            <div>
              {/* Model ID as primary name */}
              <h2 className="text-lg font-bold text-white">{competitor.modelId}</h2>
              <p className="text-xs text-gray-400">Orchestrator Agent</p>
            </div>
          </div>
          <StatusBadge status={competitor.status} />
        </div>

        {/* Stats Row */}
        <div className="mt-3 flex items-center gap-6 text-sm flex-wrap">
          <div>
            <span className="text-gray-400">Time: </span>
            <span className="font-mono text-white">{formatTime(competitor.elapsedTime)}</span>
          </div>
          <div>
            <span className="text-gray-400">Iterations: </span>
            <span className="font-mono text-white">{competitor.iterations}</span>
          </div>
          <div>
            <span className="text-gray-400">Agents: </span>
            <span className={`font-mono ${competitor.agents.length > 0 ? 'text-green-400' : 'text-gray-500'}`}>
              {competitor.agents.length}
            </span>
          </div>
          {competitor.accuracy !== null && (
            <div>
              <span className="text-gray-400">Accuracy: </span>
              <span className={`font-mono ${competitor.accuracy >= 0.99 ? 'text-green-400' : 'text-yellow-400'}`}>
                {(competitor.accuracy * 100).toFixed(1)}%
              </span>
            </div>
          )}
          {competitor.score !== null && (
            <div>
              <span className="text-gray-400">Score: </span>
              <span className="font-mono text-white font-bold">{competitor.score.toFixed(2)}</span>
            </div>
          )}
          {(competitor.status === 'running' || competitor.status === 'completed') && (
            <>
              <UsageIndicator label="CPU" value={competitor.cpuUsage} peak={competitor.peakCpu} />
              <UsageIndicator label="GPU" value={competitor.gpuUsage} peak={competitor.peakGpu} />
              <UsageIndicator label="VRAM" value={competitor.vramUsage} peak={competitor.peakVram} />
            </>
          )}
        </div>
      </div>

      {/* Tabs */}
      <div className="flex border-b border-[var(--border-color)]">
        <button
          onClick={() => setActiveTab('reasoning')}
          className={`flex-1 px-4 py-2 text-sm font-medium transition-colors ${
            activeTab === 'reasoning'
              ? 'bg-[var(--bg-panel)] text-white border-b-2 border-blue-500'
              : 'text-gray-400 hover:text-white'
          }`}
        >
          Reasoning
        </button>
        <button
          onClick={() => setActiveTab('agents')}
          className={`flex-1 px-4 py-2 text-sm font-medium transition-colors ${
            activeTab === 'agents'
              ? 'bg-[var(--bg-panel)] text-white border-b-2 border-green-500'
              : 'text-gray-400 hover:text-white'
          }`}
        >
          Agents ({competitor.agents.length})
        </button>
      </div>

      {/* Content */}
      <div className="flex-1 overflow-hidden">
        {activeTab === 'reasoning' ? (
          <div
            ref={reasoningRef}
            className="h-full overflow-y-auto p-4 bg-[var(--bg-panel)]"
            style={{ maxHeight: 'calc(100vh - 380px)' }}
          >
            {competitor.reasoning ? (
              <ReasoningDisplay
                reasoning={competitor.reasoning}
                isRunning={competitor.status === 'running'}
              />
            ) : (
              <div className="text-gray-500 text-center py-8">
                {competitor.status === 'pending'
                  ? 'Waiting to start...'
                  : 'No reasoning output yet'}
              </div>
            )}
          </div>
        ) : (
          <div
            className="h-full overflow-y-auto bg-[var(--bg-panel)] p-4"
            style={{ maxHeight: 'calc(100vh - 380px)' }}
          >
            {competitor.agents.length > 0 ? (
              <div className="space-y-4">
                {competitor.agents.map((agent, index) => (
                  <AgentCard key={index} agent={agent} index={index + 1} />
                ))}
              </div>
            ) : (
              <div className="text-gray-500 text-center py-8">
                <div className="text-4xl mb-4">🤖</div>
                <p>No AI agents created yet</p>
                <p className="text-xs mt-2 text-gray-600">
                  Agents will appear here when the model spawns LLM instances
                </p>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
