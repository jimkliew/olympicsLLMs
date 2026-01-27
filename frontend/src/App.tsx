import { useState, useEffect, useRef, useCallback } from 'react'
import CompetitorPanel from './components/CompetitorPanel'
import ScoreBoard from './components/ScoreBoard'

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

interface CompetitionEvent {
  type: string
  competitor: string
  content: string
  timestamp: string
  metadata: Record<string, unknown>
}

// Default competitors will be fetched from API
const createDefaultCompetitor = (modelId: string): CompetitorState => ({
  name: modelId,  // Use model ID as name for transparency
  modelId: modelId,
  status: 'pending',
  reasoning: '',
  codeBlocks: [],
  agents: [],
  score: null,
  accuracy: null,
  iterations: 0,
  startTime: null,
  elapsedTime: 0,
  cpuUsage: 0,
  gpuUsage: null,
  peakCpu: 0,
  peakGpu: null,
  vramUsage: null,
  peakVram: null,
})

function App() {
  const [connected, setConnected] = useState(false)
  const [competitors, setCompetitors] = useState<CompetitorState[]>([])
  const [competitionRunning, setCompetitionRunning] = useState(false)
  const [winner, setWinner] = useState<string | null>(null)
  const [competitionPrompt, setCompetitionPrompt] = useState<string>('')
  const [showPrompt, setShowPrompt] = useState(false)
  const wsRef = useRef<WebSocket | null>(null)
  const timerRef = useRef<number | null>(null)

  // Fetch available models on mount
  useEffect(() => {
    const fetchModels = async () => {
      try {
        const response = await fetch('/api/models')
        const data = await response.json()
        if (data.models && data.models.length > 0) {
          setCompetitors(data.models.map((m: { model_id: string }) =>
            createDefaultCompetitor(m.model_id)
          ))
        }
      } catch (error) {
        console.error('Failed to fetch models:', error)
        // Fallback to default
        setCompetitors([
          createDefaultCompetitor('gpt-oss:20b'),
          createDefaultCompetitor('qwen3-coder:30b'),
        ])
      }
    }

    const fetchPrompt = async () => {
      try {
        const response = await fetch('/api/prompt')
        const data = await response.json()
        if (data.prompt) {
          setCompetitionPrompt(data.prompt)
        }
      } catch (error) {
        console.error('Failed to fetch prompt:', error)
      }
    }

    fetchModels()
    fetchPrompt()
  }, [])

  const updateCompetitor = useCallback((name: string, updates: Partial<CompetitorState>) => {
    setCompetitors(prev =>
      prev.map(c => (c.name === name ? { ...c, ...updates } : c))
    )
  }, [])

  const handleEvent = useCallback((event: CompetitionEvent) => {
    const { type, competitor, content, metadata } = event

    switch (type) {
      case 'start':
        updateCompetitor(competitor, {
          status: 'running',
          startTime: Date.now(),
          // Only update modelId if provided, otherwise keep existing
          ...(metadata.model_id ? { modelId: metadata.model_id as string } : {}),
        })
        setCompetitionRunning(true)
        break

      case 'reasoning':
        setCompetitors(prev =>
          prev.map(c =>
            c.name === competitor ? { ...c, reasoning: c.reasoning + content } : c
          )
        )
        break

      case 'code_execution':
      case 'code':
        setCompetitors(prev =>
          prev.map(c =>
            c.name === competitor
              ? {
                  ...c,
                  codeBlocks: [
                    ...c.codeBlocks,
                    { language: (metadata.language as string) || 'python', code: content },
                  ],
                }
              : c
          )
        )
        break

      case 'iteration':
        updateCompetitor(competitor, {
          iterations: (metadata.iteration as number) || 0,
        })
        break

      case 'agent_created':
        setCompetitors(prev =>
          prev.map(c =>
            c.name === competitor
              ? {
                  ...c,
                  agents: [
                    ...c.agents,
                    {
                      name: (metadata.agent_name as string) || 'Unknown Agent',
                      prompt: (metadata.agent_prompt as string) || '',
                      explanation: (metadata.agent_explanation as string) || '',
                      reasoning: (metadata.agent_reasoning as string) || '',
                      iteration: (metadata.iteration as number) || 0,
                      createdAt: (metadata.created_at as string) || new Date().toISOString(),
                    },
                  ],
                }
              : c
          )
        )
        break

      case 'cleanup':
        // Reset to current competitors with fresh state
        setCompetitors(prev => prev.map(c => createDefaultCompetitor(c.modelId)))
        setWinner(null)
        setCompetitionRunning(false)
        break

      case 'resource_metrics':
        updateCompetitor(competitor, {
          cpuUsage: (metadata.cpu_percent as number) || 0,
          gpuUsage: metadata.gpu_percent as number | null,
          vramUsage: metadata.vram_percent as number | null,
        })
        break

      case 'complete':
        updateCompetitor(competitor, {
          status: (metadata.status as 'completed' | 'failed') || 'completed',
          score: (metadata.score as number) || null,
          accuracy: (metadata.accuracy as number) || null,
          iterations: (metadata.iterations as number) || 0,
          cpuUsage: (metadata.cpu_usage as number) || 0,
          gpuUsage: metadata.gpu_usage as number | null,
          peakCpu: (metadata.peak_cpu as number) || 0,
          peakGpu: metadata.peak_gpu as number | null,
          vramUsage: metadata.vram_usage as number | null,
          peakVram: metadata.peak_vram as number | null,
        })
        break

      case 'winner':
        setWinner(competitor)
        setCompetitionRunning(false)
        break

      case 'competition_end':
        setCompetitionRunning(false)
        break

      case 'connected':
        if (metadata.competitors && (metadata.competitors as Array<unknown>).length > 0) {
          const serverCompetitors = metadata.competitors as Array<{
            name: string
            model_id: string
            status: string
            score: number | null
            accuracy: number | null
            iterations: number
            cpu_usage?: number
            gpu_usage?: number | null
            peak_cpu?: number
            peak_gpu?: number | null
            vram_usage?: number | null
            peak_vram?: number | null
            agents_created?: Array<{
              name: string
              prompt: string
              explanation?: string
              reasoning: string
              iteration: number
              createdAt?: string
            }>
          }>
          setCompetitors(
            serverCompetitors.map(c => ({
              name: c.name,
              modelId: c.model_id,
              status: c.status as CompetitorState['status'],
              reasoning: '',
              codeBlocks: [],
              agents: (c.agents_created || []).map(a => ({
                name: a.name,
                prompt: a.prompt,
                explanation: a.explanation || '',
                reasoning: a.reasoning,
                iteration: a.iteration,
                createdAt: a.createdAt || new Date().toISOString(),
              })),
              score: c.score,
              accuracy: c.accuracy,
              iterations: c.iterations,
              startTime: null,
              elapsedTime: 0,
              cpuUsage: c.cpu_usage || 0,
              gpuUsage: c.gpu_usage ?? null,
              peakCpu: c.peak_cpu || 0,
              peakGpu: c.peak_gpu ?? null,
              vramUsage: c.vram_usage ?? null,
              peakVram: c.peak_vram ?? null,
            }))
          )
          setCompetitionRunning(metadata.running as boolean)
        }
        break
    }
  }, [updateCompetitor])

  // WebSocket connection
  useEffect(() => {
    const connect = () => {
      const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
      const wsUrl = `${protocol}//${window.location.host}/ws`
      const ws = new WebSocket(wsUrl)

      ws.onopen = () => {
        console.log('WebSocket connected')
        setConnected(true)
      }

      ws.onclose = () => {
        console.log('WebSocket disconnected')
        setConnected(false)
        // Reconnect after delay
        setTimeout(connect, 3000)
      }

      ws.onerror = (error) => {
        console.error('WebSocket error:', error)
      }

      ws.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data) as CompetitionEvent
          handleEvent(data)
        } catch (error) {
          console.error('Failed to parse WebSocket message:', error)
        }
      }

      wsRef.current = ws
    }

    connect()

    return () => {
      if (wsRef.current) {
        wsRef.current.close()
      }
    }
  }, [handleEvent])

  // Timer for elapsed time
  useEffect(() => {
    if (competitionRunning) {
      timerRef.current = window.setInterval(() => {
        setCompetitors(prev =>
          prev.map(c => {
            if (c.status === 'running' && c.startTime) {
              return { ...c, elapsedTime: (Date.now() - c.startTime) / 1000 }
            }
            return c
          })
        )
      }, 100)
    } else if (timerRef.current) {
      clearInterval(timerRef.current)
    }

    return () => {
      if (timerRef.current) {
        clearInterval(timerRef.current)
      }
    }
  }, [competitionRunning])

  const startCompetition = async () => {
    try {
      const response = await fetch('/api/competition/start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          csv_rows: 100,
          max_iterations: 50,
          timeout_seconds: 600,
        }),
      })

      if (!response.ok) {
        throw new Error('Failed to start event')
      }

      // Reset state
      setCompetitors(
        competitors.map(c => createDefaultCompetitor(c.modelId))
      )
      setWinner(null)
    } catch (error) {
      console.error('Error starting event:', error)
    }
  }

  const stopCompetition = async () => {
    try {
      await fetch('/api/competition/stop', { method: 'POST' })
      setCompetitionRunning(false)
    } catch (error) {
      console.error('Error stopping competition:', error)
    }
  }

  const cleanupWorkspaces = async () => {
    if (competitionRunning) {
      alert('Cannot cleanup while competition is running')
      return
    }

    if (!confirm('This will delete all competition data. Are you sure?')) {
      return
    }

    try {
      const response = await fetch('/api/competition/cleanup', { method: 'POST' })
      const data = await response.json()
      if (data.error) {
        alert(data.error)
      }
      // State will be reset via WebSocket cleanup event
    } catch (error) {
      console.error('Error cleaning up:', error)
    }
  }

  // Dynamic grid columns based on competitor count
  const gridCols = competitors.length <= 2 ? 'grid-cols-2' : competitors.length === 3 ? 'grid-cols-3' : 'grid-cols-2 lg:grid-cols-4'

  return (
    <div className="min-h-screen bg-[var(--bg-dark)] flex flex-col">
      {/* Header */}
      <header className="border-b border-[var(--border-color)] px-6 py-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-4">
            {/* Olympics Rings Icon */}
            <div className="flex items-center gap-1">
              <span className="text-2xl">🏅</span>
            </div>
            <div>
              <h1 className="text-2xl font-bold bg-gradient-to-r from-yellow-400 via-red-500 to-blue-500 bg-clip-text text-transparent">
                ORCHESTRATOR AGENT OLYMPICS
              </h1>
              <p className="text-xs text-gray-500 uppercase tracking-wider">Event 1: Prompt Engineering</p>
            </div>
            <div className={`flex items-center gap-2 px-3 py-1 rounded-full text-sm ${
              connected ? 'bg-green-500/20 text-green-400' : 'bg-red-500/20 text-red-400'
            }`}>
              <span className={`w-2 h-2 rounded-full ${
                connected ? 'bg-green-400' : 'bg-red-400'
              } ${connected ? '' : 'animate-pulse'}`} />
              {connected ? 'Connected' : 'Disconnected'}
            </div>
          </div>

          <div className="flex items-center gap-4">
            <button
              onClick={() => setShowPrompt(!showPrompt)}
              className="px-4 py-2 bg-yellow-500/20 text-yellow-400 border border-yellow-500/50 rounded-lg text-sm
                       hover:bg-yellow-500/30 transition-all duration-200"
            >
              {showPrompt ? 'Hide Rules' : 'Show Rules'}
            </button>
            {!competitionRunning ? (
              <button
                onClick={startCompetition}
                disabled={!connected || competitors.length === 0}
                className="px-6 py-2 bg-gradient-to-r from-yellow-500 via-red-500 to-blue-600 rounded-lg font-semibold
                         hover:from-yellow-600 hover:via-red-600 hover:to-blue-700 disabled:opacity-50 disabled:cursor-not-allowed
                         transition-all duration-200"
              >
                Start Event
              </button>
            ) : (
              <button
                onClick={stopCompetition}
                className="px-6 py-2 bg-red-500/20 text-red-400 border border-red-500/50 rounded-lg font-semibold
                         hover:bg-red-500/30 transition-all duration-200"
              >
                Stop Event
              </button>
            )}
          </div>
        </div>

        {/* Models Info */}
        <div className="mt-3 flex items-center gap-2 text-sm text-gray-400">
          <span>Competitors:</span>
          {competitors.map((c, i) => (
            <span key={c.modelId} className="px-2 py-0.5 bg-gray-700 rounded text-gray-300">
              {c.modelId}
              {i < competitors.length - 1 && <span className="ml-2 text-gray-500">vs</span>}
            </span>
          ))}
        </div>
      </header>

      {/* Competition Prompt (Collapsible) */}
      {showPrompt && competitionPrompt && (
        <div className="border-b border-[var(--border-color)] bg-[#1e1e2e] px-6 py-4">
          <div className="flex items-center gap-2 mb-3">
            <span className="text-yellow-400">📜</span>
            <h3 className="text-lg font-semibold text-yellow-400">Competition Rules & Starting Prompt</h3>
          </div>
          <div className="bg-[#0d0d14] rounded-lg p-4 border border-yellow-500/30 max-h-64 overflow-y-auto">
            <pre className="text-xs text-gray-300 whitespace-pre-wrap font-mono">
              {competitionPrompt}
            </pre>
          </div>
          <p className="mt-2 text-xs text-gray-500">
            This prompt is given to each orchestrator model. They must create AI agents with effective prompts.
          </p>
        </div>
      )}

      {/* Winner Banner */}
      {winner && (
        <div className="bg-gradient-to-r from-yellow-500/20 via-yellow-400/30 to-yellow-500/20 border-b border-yellow-500/50 px-6 py-4 text-center">
          <span className="text-2xl mr-2">🏆</span>
          <span className="text-xl font-bold text-yellow-400">
            Winner: {winner}
          </span>
          <span className="text-2xl ml-2">🏆</span>
        </div>
      )}

      {/* Main Content */}
      <main className="flex-1 flex">
        {/* Competitor Panels */}
        <div className={`flex-1 grid ${gridCols} gap-0`}>
          {competitors.map((competitor, index) => (
            <CompetitorPanel
              key={competitor.modelId}
              competitor={competitor}
              isWinner={winner === competitor.name}
              side={index === 0 ? 'left' : 'right'}
              totalCompetitors={competitors.length}
            />
          ))}
        </div>
      </main>

      {/* Score Board */}
      <ScoreBoard competitors={competitors} />

      {/* Cleanup Footer */}
      <footer className="border-t border-[var(--border-color)] bg-[var(--bg-dark)] px-6 py-4">
        <div className="flex items-center justify-between">
          <div className="text-sm text-gray-500">
            Data is preserved until cleanup. Review results before clearing.
          </div>
          <button
            onClick={cleanupWorkspaces}
            disabled={competitionRunning}
            className="px-4 py-2 bg-gray-700/50 text-gray-400 border border-gray-600 rounded-lg text-sm
                     hover:bg-red-500/20 hover:text-red-400 hover:border-red-500/50
                     disabled:opacity-50 disabled:cursor-not-allowed
                     transition-all duration-200"
          >
            Clean Up All Workspaces
          </button>
        </div>
      </footer>
    </div>
  )
}

export default App
