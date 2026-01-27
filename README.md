# Orchestrator Agent Prompting Contest

> *What if LLMs competed in prompt engineering?*

An experimental framework where AI models compete head-to-head by crafting prompts for subordinate AI agents. Instead of LLMs directly solving tasks, they act as **orchestrators** - designing prompts that instruct other AI agents to do the work.

## The Concept

Traditional AI benchmarks measure how well a model answers questions or solves problems. This project flips that paradigm: **we measure how well an LLM can delegate to other LLMs.**

Each competitor receives the same challenge: convert a CSV file to XLSX and back to CSV. But here's the twist - they **cannot** do it themselves. They must:

1. Design a prompt for Agent 1 (CSV to XLSX converter)
2. Explain their prompt design reasoning
3. Call Agent 1 via API and execute its code
4. Design a prompt for Agent 2 (XLSX to CSV converter)
5. Explain their prompt design reasoning
6. Call Agent 2 and execute its code
7. Verify the output matches the original

The winning model is the one whose agents produce the most accurate output in the shortest time.

## Why This Matters

As AI systems become more agentic, the ability to coordinate multiple AI components becomes crucial. This contest explores:

- **Prompt Engineering Quality**: How well can an LLM craft instructions for another LLM?
- **Meta-Cognition**: Can models explain *why* they designed prompts a certain way?
- **Delegation Skills**: Which models are best at breaking down tasks for agents?

## Features

- **Real-time Dashboard**: Watch all competitors race in parallel with live reasoning streams
- **Dynamic Model Detection**: Automatically discovers all Ollama models on your system
- **Agent Transparency**: See every prompt passed to subordinate agents and why
- **Olympics Theme**: Gold, silver, bronze medals for the podium

## Quick Start

### Prerequisites

- Python 3.11+
- [Ollama](https://ollama.com/) with at least 2 models installed
- Node.js 18+ (for frontend development)

### Installation

```bash
# Clone the repository
git clone https://github.com/jimkliew/olympicsLLMs.git
cd olympicsLLMs

# Create virtual environment
python -m venv .venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate

# Install Python dependencies
pip install -e .

# Build frontend
cd frontend
npm install
npm run build
cd ..
```

### Running

```bash
# Start the server
python -m olympics.websocket_server

# Open dashboard at http://localhost:8000
```

## Architecture

```
src/olympics/
├── config.py           # Competition configuration and prompts
├── orchestrator.py     # Core competition logic
├── websocket_server.py # FastAPI server with WebSocket streaming
├── ollama_client.py    # Ollama API client
├── sandbox.py          # Isolated execution environment
├── verifier.py         # Output verification and scoring
└── data_generator.py   # Test CSV generation

frontend/src/
├── App.tsx                      # Main dashboard
├── components/
│   ├── CompetitorPanel.tsx      # Individual competitor view
│   ├── ScoreBoard.tsx           # Podium-style rankings
│   └── CodeViewer.tsx           # Syntax-highlighted code display
```

## How Scoring Works

**Score = (Accuracy * 0.7) + (Speed * 0.3)**

- **Accuracy** (70%): How closely the final CSV matches the original
- **Speed** (30%): Normalized completion time vs timeout

## API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/models` | GET | List available Ollama models |
| `/api/prompt` | GET | Get competition prompt template |
| `/api/status` | GET | Get current competition status |
| `/api/competition/start` | POST | Start a new competition |
| `/api/competition/stop` | POST | Stop running competition |
| `/api/competition/cleanup` | POST | Clean up workspace data |
| `/ws` | WebSocket | Real-time event stream |

## License

MIT
