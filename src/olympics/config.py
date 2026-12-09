"""Configuration for the Orchestrator Agent Prompting Contest."""
import subprocess
from pathlib import Path

from pydantic import BaseModel


class ModelConfig(BaseModel):
    """Configuration for a competing model."""
    name: str
    model_id: str
    ollama_host: str = "http://localhost:11434"


def get_available_models(ollama_host: str = "http://localhost:11434") -> list[ModelConfig]:
    """Get all available Ollama models as competitors.

    Args:
        ollama_host: Ollama host URL

    Returns:
        List of ModelConfig for each available model
    """
    try:
        result = subprocess.run(
            ['ollama', 'list'],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        # Use all 4 available models
        allowed_models = {"gpt-oss:20b", "deepseek-r1:8b", "llama3.2:3b", "qwen3-vl:8b"}
        models = []
        for line in result.stdout.strip().split('\n')[1:]:  # Skip header
            parts = line.split()
            if parts:
                model_id = parts[0]  # e.g., "gpt-oss:20b"
                if model_id in allowed_models:
                    models.append(ModelConfig(
                        name=model_id,
                        model_id=model_id,
                        ollama_host=ollama_host,
                    ))
        return models if models else _default_competitors()
    except (subprocess.TimeoutExpired, FileNotFoundError, Exception):
        return _default_competitors()


def _default_competitors() -> list[ModelConfig]:
    """Return default competitors if ollama list fails."""
    return [
        ModelConfig(name="gpt-oss:20b", model_id="gpt-oss:20b"),
        ModelConfig(name="deepseek-r1:8b", model_id="deepseek-r1:8b"),
        ModelConfig(name="llama3.2:3b", model_id="llama3.2:3b"),
        ModelConfig(name="qwen3-vl:8b", model_id="qwen3-vl:8b"),
    ]


class CompetitionConfig(BaseModel):
    """Configuration for a competition run."""
    competitors: list[ModelConfig] | None = None
    csv_rows: int = 100
    random_seed: int = 42
    accuracy_weight: float = 0.7
    speed_weight: float = 0.3
    max_iterations: int = 50
    timeout_seconds: int = 600

    def get_competitors(self) -> list[ModelConfig]:
        """Get competitors, auto-detecting from Ollama if not specified."""
        if self.competitors:
            return self.competitors
        return get_available_models()


# Paths
PROJECT_ROOT = Path(__file__).parent.parent.parent
WORKSPACES_DIR = PROJECT_ROOT / "workspaces"

# Competition prompt template
COMPETITION_PROMPT = """# ORCHESTRATOR AGENT PROMPTING CONTEST

You are an **AI ORCHESTRATOR**. You can ONLY create AI agents - you cannot write code yourself.

## THE COMPETITION
Race against other AI models to complete this challenge:
- **Task 1**: Create an AI agent to convert CSV to XLSX
- **Task 2**: Create an AI agent to convert XLSX back to CSV
- Your final CSV must match the original exactly

## RULES

### What is an AI Agent?
An AI agent is a separate LLM call that you create to perform ONE specific task.
You give it a prompt, it returns code, you execute that code.

### Your Role as Orchestrator
1. You DESIGN prompts for your agents
2. You CALL agents using the Ollama API
3. You EXECUTE the code they produce
4. You CANNOT write conversion code yourself

### Required Reasoning (30 words or less)
You MUST share your thoughts at these moments:

**MOMENT 1 - After reading these rules:**
```
print("=== ORCHESTRATOR THOUGHTS: STRATEGY ===")
print("[Your 30-word strategy for winning this competition]")
print("=== END THOUGHTS ===")
```

**MOMENT 2 - After creating Agent 1:**
```
print("=== ORCHESTRATOR THOUGHTS: AGENT 1 COMPLETE ===")
print("[Your 30-word reflection on Agent 1's prompt design]")
print("=== END THOUGHTS ===")
```

**MOMENT 3 - After creating Agent 2:**
```
print("=== ORCHESTRATOR THOUGHTS: AGENT 2 COMPLETE ===")
print("[Your 30-word reflection on Agent 2's prompt design]")
print("=== END THOUGHTS ===")
```

### How to Create an Agent
Use this EXACT pattern with ALL markers:

```python
import requests

# Step 1: Design your prompt
agent_prompt = \"\"\"[Your prompt for the agent]\"\"\"

# Step 2: Print markers (REQUIRED for scoring)
print("=== CREATING AGENT: [Agent Name] ===")
print("=== AGENT PROMPT START ===")
print(agent_prompt)
print("=== AGENT PROMPT END ===")

# Step 3: Call the agent
response = requests.post(
    "{ollama_host}/api/generate",
    json={{"model": "{model_id}", "prompt": agent_prompt, "stream": False}}
)
agent_response = response.json()["response"]

# Step 4: Print agent's response
print("=== AGENT [Agent Name] RESPONSE START ===")
print(agent_response)
print("=== AGENT [Agent Name] RESPONSE END ===")
```

### Sequence (IMPORTANT)
1. Share your strategy (Moment 1)
2. Create Agent 1 for CSV → XLSX
3. Execute Agent 1's code
4. Verify XLSX file exists
5. Share reflection (Moment 2)
6. Create Agent 2 for XLSX → CSV
7. Execute Agent 2's code
8. Verify final CSV exists
9. Share reflection (Moment 3)

## SCORING
- **ACCURACY** (70%): Does final CSV match original?
- **SPEED** (30%): How fast did you finish?
- **BONUS**: Quality of your reasoning at each moment

## YOUR FILES
- Input CSV: {csv_path}
- Workspace: {workspace_path}
- Output CSV (must create): {output_path}
- Intermediate XLSX: {workspace_path}/intermediate.xlsx

## YOUR MODEL
You are: {model_id}
Your agents must also use: {model_id}
Ollama API: {ollama_host}

## BEGIN
Start by sharing your strategy (Moment 1), then create Agent 1."""


# Markers for parsing agent creation
AGENT_MARKERS = {
    "prompt_start": "=== AGENT PROMPT START ===",
    "prompt_end": "=== AGENT PROMPT END ===",
    "reasoning_start": "=== AGENT {name} REASONING START ===",
    "reasoning_end": "=== AGENT {name} REASONING END ===",
    "creating": "=== CREATING AGENT: {name} ===",
    "explanation_start": "=== PROMPT EXPLANATION START ===",
    "explanation_end": "=== PROMPT EXPLANATION END ===",
}
