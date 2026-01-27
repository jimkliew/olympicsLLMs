import { Prism as SyntaxHighlighter } from 'react-syntax-highlighter'
import { oneDark } from 'react-syntax-highlighter/dist/esm/styles/prism'

interface Props {
  code: string
  language: string
  index: number
}

export default function CodeViewer({ code, language, index }: Props) {
  const normalizedLanguage = language.toLowerCase()
  const displayLanguage = {
    py: 'python',
    python: 'python',
    js: 'javascript',
    javascript: 'javascript',
    ts: 'typescript',
    typescript: 'typescript',
    bash: 'bash',
    sh: 'bash',
    shell: 'bash',
  }[normalizedLanguage] || 'text'

  return (
    <div className="rounded-lg overflow-hidden border border-[var(--border-color)]">
      {/* Header */}
      <div className="flex items-center justify-between px-4 py-2 bg-[#1e1e2e] border-b border-[var(--border-color)]">
        <div className="flex items-center gap-2">
          <span className="text-xs text-gray-400">Block #{index}</span>
          <span className="px-2 py-0.5 rounded text-xs bg-purple-500/20 text-purple-400">
            {displayLanguage}
          </span>
        </div>
        <button
          onClick={() => navigator.clipboard.writeText(code)}
          className="text-xs text-gray-400 hover:text-white transition-colors"
        >
          Copy
        </button>
      </div>

      {/* Code */}
      <SyntaxHighlighter
        language={displayLanguage}
        style={oneDark}
        customStyle={{
          margin: 0,
          padding: '1rem',
          fontSize: '0.8rem',
          background: '#1e1e2e',
          maxHeight: '400px',
        }}
        showLineNumbers
        wrapLines
      >
        {code}
      </SyntaxHighlighter>
    </div>
  )
}
