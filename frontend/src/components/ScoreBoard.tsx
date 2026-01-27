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
  competitors: CompetitorState[]
}

function formatTime(seconds: number): string {
  const mins = Math.floor(seconds / 60)
  const secs = Math.floor(seconds % 60)
  return `${mins}m ${secs}s`
}

export default function ScoreBoard({ competitors }: Props) {
  // Sort by score (highest first)
  const sorted = [...competitors].sort((a, b) => {
    if (a.score === null && b.score === null) return 0
    if (a.score === null) return 1
    if (b.score === null) return -1
    return b.score - a.score
  })

  const maxScore = Math.max(...competitors.map(c => c.score || 0), 1)

  // Medal configs
  const medals = ['🥇', '🥈', '🥉']
  const medalColors = [
    'from-yellow-400 to-yellow-600',
    'from-gray-300 to-gray-500',
    'from-amber-600 to-amber-800',
  ]
  const medalBgColors = [
    'bg-yellow-500/20 border-yellow-500/50',
    'bg-gray-400/20 border-gray-400/50',
    'bg-amber-600/20 border-amber-600/50',
  ]

  return (
    <footer className="border-t border-[var(--border-color)] bg-[var(--bg-panel)] px-6 py-4">
      <div className="flex items-center gap-8">
        <h3 className="text-sm font-bold text-yellow-400 uppercase tracking-wider flex items-center gap-2">
          <span>🏅</span> Podium
        </h3>

        <div className="flex-1 flex items-center gap-6">
          {sorted.map((competitor, index) => {
            const scorePercent = competitor.score !== null
              ? (competitor.score / maxScore) * 100
              : 0
            const hasMedal = index < 3 && competitor.score !== null
            const medal = medals[index] || ''
            const medalColor = medalColors[index] || 'from-blue-400 to-purple-500'
            const medalBg = medalBgColors[index] || 'bg-blue-500/20 border-blue-500/50'

            return (
              <div key={competitor.modelId} className="flex-1 max-w-md">
                <div className="flex items-center justify-between mb-1">
                  <div className="flex items-center gap-2">
                    {hasMedal ? (
                      <span className={`text-lg px-2 py-0.5 rounded border ${medalBg}`}>
                        {medal}
                      </span>
                    ) : (
                      <span className="text-gray-600 text-sm px-2">#{index + 1}</span>
                    )}
                    {/* Show model ID as the name */}
                    <span className="text-sm font-medium text-white">{competitor.modelId}</span>
                  </div>
                  <div className="flex items-center gap-4 text-xs text-gray-400">
                    {competitor.accuracy !== null && (
                      <span className="flex items-center gap-1">
                        <span className="text-gray-500">Acc:</span>
                        <span className={competitor.accuracy >= 0.99 ? 'text-green-400' : 'text-yellow-400'}>
                          {(competitor.accuracy * 100).toFixed(1)}%
                        </span>
                      </span>
                    )}
                    <span className="flex items-center gap-1">
                      <span className="text-gray-500">Time:</span>
                      <span>{formatTime(competitor.elapsedTime)}</span>
                    </span>
                    {competitor.peakCpu > 0 && (
                      <span className="flex items-center gap-1">
                        <span className="text-gray-500">CPU:</span>
                        <span className={competitor.peakCpu < 80 ? 'text-green-400' : 'text-yellow-400'}>
                          {competitor.peakCpu.toFixed(0)}%
                        </span>
                      </span>
                    )}
                    {competitor.peakGpu !== null && competitor.peakGpu > 0 && (
                      <span className="flex items-center gap-1">
                        <span className="text-gray-500">GPU:</span>
                        <span className={competitor.peakGpu < 80 ? 'text-green-400' : 'text-yellow-400'}>
                          {competitor.peakGpu.toFixed(0)}%
                        </span>
                      </span>
                    )}
                    {competitor.peakVram !== null && competitor.peakVram > 0 && (
                      <span className="flex items-center gap-1">
                        <span className="text-gray-500">VRAM:</span>
                        <span className={competitor.peakVram < 80 ? 'text-green-400' : 'text-yellow-400'}>
                          {competitor.peakVram.toFixed(0)}%
                        </span>
                      </span>
                    )}
                    {competitor.score !== null && (
                      <span className={`font-bold px-2 py-0.5 rounded ${
                        hasMedal ? `bg-gradient-to-r ${medalColor} text-black` : 'text-white'
                      }`}>
                        {competitor.score.toFixed(2)} pts
                      </span>
                    )}
                  </div>
                </div>

                {/* Progress bar */}
                <div className="h-2 bg-gray-700 rounded-full overflow-hidden">
                  <div
                    className={`h-full transition-all duration-500 bg-gradient-to-r ${
                      hasMedal ? medalColor : 'from-blue-400 to-purple-500'
                    }`}
                    style={{ width: `${scorePercent}%` }}
                  />
                </div>
              </div>
            )
          })}
        </div>
      </div>
    </footer>
  )
}
