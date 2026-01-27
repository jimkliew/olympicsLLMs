"""Orchestrate the competition between two LLM models."""
import asyncio
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Callable

from .config import AGENT_MARKERS, COMPETITION_PROMPT, CompetitionConfig, ModelConfig, WORKSPACES_DIR
from .data_generator import generate_financial_csv
from .ollama_client import OllamaClient, ParsedResponse, StreamEvent
from .resource_monitor import ResourceMonitor, ResourceSnapshot, CompetitorMetrics
from .sandbox import Sandbox, SandboxEvent, SandboxManager
from .verifier import VerificationResult, calculate_score, compare_csvs


class CompetitorStatus(str, Enum):
    """Status of a competitor in the competition."""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass
class AgentInfo:
    """Information about an AI agent created by a competitor."""
    name: str
    prompt: str
    reasoning: str = ""
    explanation: str = ""  # Why this prompt was optimal
    iteration: int = 0
    created_at: datetime = field(default_factory=datetime.now)


@dataclass
class CompetitorState:
    """State tracking for a competitor."""
    name: str
    model: ModelConfig
    status: CompetitorStatus = CompetitorStatus.PENDING
    start_time: float | None = None
    end_time: float | None = None
    reasoning_log: list[str] = field(default_factory=list)
    code_blocks: list[dict] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)
    agents_created: list[AgentInfo] = field(default_factory=list)
    iterations: int = 0
    verification: VerificationResult | None = None
    score: float | None = None
    error: str | None = None
    # Resource metrics
    cpu_usage: float = 0.0
    gpu_usage: float | None = None
    peak_cpu: float = 0.0
    peak_gpu: float | None = None
    vram_usage: float | None = None
    peak_vram: float | None = None


@dataclass
class CompetitionEvent:
    """Event emitted during competition."""
    event_type: str
    competitor: str
    content: str
    timestamp: datetime = field(default_factory=datetime.now)
    metadata: dict = field(default_factory=dict)


class Competition:
    """Manages a single competition run between models."""

    def __init__(
        self,
        config: CompetitionConfig | None = None,
        on_event: Callable[[CompetitionEvent], None] | None = None,
    ):
        self.config = config or CompetitionConfig()
        self.on_event = on_event
        self.sandbox_manager = SandboxManager(base_dir=WORKSPACES_DIR)
        self.competitors: dict[str, CompetitorState] = {}
        self.original_csv: Path | None = None
        self.competition_id = f"comp_{int(time.time())}"

        # Resource monitor with callback to emit events
        def on_resource_metrics(competitor_name: str, snapshot: ResourceSnapshot):
            self.emit_event(CompetitionEvent(
                event_type="resource_metrics",
                competitor=competitor_name,
                content="Resource metrics update",
                metadata={
                    "cpu_percent": round(snapshot.cpu_percent, 1),
                    "memory_percent": round(snapshot.memory_percent, 1),
                    "gpu_percent": round(snapshot.gpu_percent, 1) if snapshot.gpu_percent is not None else None,
                    "vram_percent": round(snapshot.gpu_memory_percent, 1) if snapshot.gpu_memory_percent is not None else None,
                },
            ))

        self.resource_monitor = ResourceMonitor(
            sample_interval=0.5,
            on_metrics=on_resource_metrics,
        )

    def emit_event(self, event: CompetitionEvent):
        """Emit a competition event."""
        if self.on_event:
            self.on_event(event)

    def _parse_agents_from_output(
        self,
        output: str,
        iteration: int,
    ) -> list[AgentInfo]:
        """Parse agent creation info from execution output.

        Looks for markers like:
        === CREATING AGENT: AgentName ===
        === AGENT PROMPT START ===
        ... prompt content ...
        === AGENT PROMPT END ===
        === PROMPT EXPLANATION START ===
        ... explanation content ...
        === PROMPT EXPLANATION END ===
        === AGENT AgentName REASONING START ===
        ... reasoning content ...
        === AGENT AgentName REASONING END ===
        """
        agents = []

        # Find all agent creations
        creating_pattern = r"=== CREATING AGENT: (.+?) ==="
        prompt_pattern = r"=== AGENT PROMPT START ===\n(.*?)\n=== AGENT PROMPT END ==="
        explanation_pattern = r"=== PROMPT EXPLANATION START ===\n(.*?)\n=== PROMPT EXPLANATION END ==="
        reasoning_pattern = r"=== AGENT (.+?) REASONING START ===\n(.*?)\n=== AGENT \1 REASONING END ==="

        # Find agent names
        agent_names = re.findall(creating_pattern, output)

        # Find all prompts (in order)
        prompts = re.findall(prompt_pattern, output, re.DOTALL)

        # Find all explanations (in order, one per agent)
        explanations = re.findall(explanation_pattern, output, re.DOTALL)

        # Find all reasoning blocks
        reasoning_matches = re.findall(reasoning_pattern, output, re.DOTALL)
        reasoning_dict = {name: reasoning for name, reasoning in reasoning_matches}

        # Match them up
        for i, name in enumerate(agent_names):
            prompt = prompts[i] if i < len(prompts) else ""
            explanation = explanations[i] if i < len(explanations) else ""
            reasoning = reasoning_dict.get(name, "")

            agents.append(AgentInfo(
                name=name,
                prompt=prompt.strip(),
                explanation=explanation.strip(),
                reasoning=reasoning.strip(),
                iteration=iteration,
                created_at=datetime.now(),
            ))

        return agents

    async def setup(self) -> Path:
        """Set up the competition environment.

        Returns:
            Path to the generated CSV file
        """
        # Create competition directory
        comp_dir = WORKSPACES_DIR / self.competition_id
        comp_dir.mkdir(parents=True, exist_ok=True)

        # Generate test CSV
        self.original_csv = comp_dir / "original_data.csv"
        generate_financial_csv(
            self.original_csv,
            num_rows=self.config.csv_rows,
            seed=self.config.random_seed,
        )

        self.emit_event(CompetitionEvent(
            event_type="setup",
            competitor="system",
            content=f"Generated test CSV with {self.config.csv_rows} rows",
            metadata={"csv_path": str(self.original_csv)},
        ))

        # Initialize competitor states (auto-detect models if not specified)
        for model_config in self.config.get_competitors():
            self.competitors[model_config.name] = CompetitorState(
                name=model_config.name,
                model=model_config,
            )

        return self.original_csv

    async def run_competitor(
        self,
        competitor_name: str,
    ) -> CompetitorState:
        """Run a single competitor through the competition.

        Args:
            competitor_name: Name of the competitor

        Returns:
            Final CompetitorState
        """
        state = self.competitors[competitor_name]
        model_config = state.model

        # Create sandbox for this competitor
        sandbox_id = f"{self.competition_id}_{competitor_name.replace(' ', '_').lower()}"

        def on_sandbox_event(event: SandboxEvent):
            self.emit_event(CompetitionEvent(
                event_type=f"sandbox_{event.event_type}",
                competitor=competitor_name,
                content=event.content,
                metadata=event.metadata,
            ))

        sandbox = await self.sandbox_manager.create_sandbox(
            sandbox_id=sandbox_id,
            on_event=on_sandbox_event,
        )

        # Copy input CSV to sandbox
        input_csv = await sandbox.copy_input_file(
            self.original_csv,
            filename="input_data.csv",
        )

        output_csv = sandbox.get_output_path() / "final_output.csv"

        # Prepare the prompt
        prompt = COMPETITION_PROMPT.format(
            csv_path=str(input_csv),
            workspace_path=str(sandbox.workspace),
            output_path=str(output_csv),
            model_id=model_config.model_id,
            ollama_host=model_config.ollama_host,
        )

        # Initialize Ollama client
        async with OllamaClient(
            host=model_config.ollama_host,
            model=model_config.model_id,
        ) as client:
            # Check connection
            if not await client.check_connection():
                state.status = CompetitorStatus.FAILED
                state.error = f"Cannot connect to Ollama at {model_config.ollama_host}"
                return state

            state.status = CompetitorStatus.RUNNING
            state.start_time = time.time()

            # Start resource monitoring for this competitor
            await self.resource_monitor.start_monitoring(competitor_name)

            self.emit_event(CompetitionEvent(
                event_type="start",
                competitor=competitor_name,
                content=f"Starting competition with model {model_config.model_id}",
                metadata={"model_id": model_config.model_id},
            ))

            # Main competition loop
            messages = [
                {"role": "user", "content": prompt},
            ]

            while state.iterations < self.config.max_iterations:
                state.iterations += 1

                self.emit_event(CompetitionEvent(
                    event_type="iteration",
                    competitor=competitor_name,
                    content=f"Iteration {state.iterations}",
                    metadata={"iteration": state.iterations},
                ))

                # Get model response
                full_response = ""

                def on_stream_event(event: StreamEvent):
                    if event.event_type == "reasoning":
                        self.emit_event(CompetitionEvent(
                            event_type="reasoning",
                            competitor=competitor_name,
                            content=event.content,
                        ))

                try:
                    async for chunk in client.chat_stream(messages, on_event=on_stream_event):
                        full_response += chunk

                except Exception as e:
                    state.error = f"Error during model response: {e}"
                    state.status = CompetitorStatus.FAILED
                    break

                # Parse the response
                parsed = client.parse_response(full_response)
                state.reasoning_log.append(full_response)
                state.code_blocks.extend(parsed.code_blocks)
                state.actions.extend(parsed.actions)

                # Add assistant response to messages
                messages.append({"role": "assistant", "content": full_response})

                # Extract and execute any code blocks
                execution_results = []

                for i, code_block in enumerate(parsed.code_blocks):
                    if code_block["language"] in ("python", "py", ""):
                        self.emit_event(CompetitionEvent(
                            event_type="code_execution",
                            competitor=competitor_name,
                            content=code_block["code"],
                            metadata={"language": code_block["language"]},
                        ))

                        result = await sandbox.execute_python(
                            code_block["code"],
                            filename=f"iteration_{state.iterations}_block_{i}.py",
                            timeout=120.0,  # Increased for agent calls
                        )

                        # Parse any agents created from the output
                        agents_found = self._parse_agents_from_output(
                            result.stdout,
                            state.iterations,
                        )

                        for agent in agents_found:
                            state.agents_created.append(agent)
                            self.emit_event(CompetitionEvent(
                                event_type="agent_created",
                                competitor=competitor_name,
                                content=f"Created agent: {agent.name}",
                                metadata={
                                    "agent_name": agent.name,
                                    "agent_prompt": agent.prompt,
                                    "agent_explanation": agent.explanation,
                                    "agent_reasoning": agent.reasoning,
                                    "iteration": agent.iteration,
                                    "created_at": agent.created_at.isoformat(),
                                },
                            ))

                        execution_results.append({
                            "code": code_block["code"][:200] + "..." if len(code_block["code"]) > 200 else code_block["code"],
                            "success": result.success,
                            "stdout": result.stdout,
                            "stderr": result.stderr,
                            "agents_created": len(agents_found),
                        })

                    elif code_block["language"] in ("bash", "sh", "shell"):
                        self.emit_event(CompetitionEvent(
                            event_type="command_execution",
                            competitor=competitor_name,
                            content=code_block["code"],
                        ))

                        result = await sandbox.execute_command(
                            code_block["code"],
                            timeout=30.0,
                        )

                        execution_results.append({
                            "command": code_block["code"],
                            "success": result.success,
                            "stdout": result.stdout,
                            "stderr": result.stderr,
                        })

                # Check if output file exists
                if output_csv.exists():
                    self.emit_event(CompetitionEvent(
                        event_type="output_detected",
                        competitor=competitor_name,
                        content=f"Output file created: {output_csv}",
                    ))

                    # Verify the output
                    state.verification = compare_csvs(self.original_csv, output_csv)

                    if state.verification.accuracy >= 0.99:
                        # Task completed successfully
                        state.status = CompetitorStatus.COMPLETED
                        state.end_time = time.time()
                        break

                # Prepare feedback for the model
                if execution_results:
                    feedback_parts = ["Execution results:"]
                    for j, res in enumerate(execution_results):
                        feedback_parts.append(f"\nBlock {j + 1}:")
                        feedback_parts.append(f"Success: {res['success']}")
                        if res.get("stdout"):
                            feedback_parts.append(f"Output:\n{res['stdout'][:1000]}")
                        if res.get("stderr"):
                            feedback_parts.append(f"Errors:\n{res['stderr'][:500]}")

                    if output_csv.exists() and state.verification:
                        feedback_parts.append(f"\nOutput file exists. Current accuracy: {state.verification.accuracy * 100:.1f}%")
                        if state.verification.accuracy < 1.0:
                            feedback_parts.append("The output doesn't match the original perfectly yet.")
                    else:
                        feedback_parts.append(f"\nOutput file at {output_csv} does not exist yet.")

                    feedback_parts.append("\nContinue working toward the goal. Show your reasoning and next steps.")

                    messages.append({"role": "user", "content": "\n".join(feedback_parts)})
                else:
                    # No code was executed
                    messages.append({
                        "role": "user",
                        "content": "You need to write and execute code to complete the task. "
                                   "Write Python code in ```python blocks or shell commands in ```bash blocks. "
                                   "Continue working toward the goal.",
                    })

                # Check timeout
                elapsed = time.time() - state.start_time
                if elapsed > self.config.timeout_seconds:
                    state.error = f"Timeout after {elapsed:.1f} seconds"
                    state.status = CompetitorStatus.FAILED
                    break

            # Final verification if not already done
            if state.status == CompetitorStatus.RUNNING:
                if output_csv.exists():
                    state.verification = compare_csvs(self.original_csv, output_csv)
                    state.status = CompetitorStatus.COMPLETED
                else:
                    state.status = CompetitorStatus.FAILED
                    state.error = "Failed to produce output file"

                state.end_time = time.time()

            # Calculate score
            if state.verification and state.start_time and state.end_time:
                execution_time = state.end_time - state.start_time
                state.score = calculate_score(
                    accuracy=state.verification.accuracy,
                    execution_time=execution_time,
                    max_time=self.config.timeout_seconds,
                    accuracy_weight=self.config.accuracy_weight,
                    speed_weight=self.config.speed_weight,
                )

            # Stop resource monitoring and capture final metrics
            final_metrics = await self.resource_monitor.stop_monitoring(competitor_name)
            state.cpu_usage = final_metrics.cpu_usage
            state.gpu_usage = final_metrics.gpu_usage
            state.peak_cpu = final_metrics.peak_cpu
            state.peak_gpu = final_metrics.peak_gpu
            state.vram_usage = final_metrics.vram_usage
            state.peak_vram = final_metrics.peak_vram

            self.emit_event(CompetitionEvent(
                event_type="complete",
                competitor=competitor_name,
                content=f"Completed with status: {state.status.value}",
                metadata={
                    "status": state.status.value,
                    "score": state.score,
                    "accuracy": state.verification.accuracy if state.verification else 0,
                    "iterations": state.iterations,
                    "cpu_usage": round(state.cpu_usage, 1),
                    "gpu_usage": round(state.gpu_usage, 1) if state.gpu_usage is not None else None,
                    "peak_cpu": round(state.peak_cpu, 1),
                    "peak_gpu": round(state.peak_gpu, 1) if state.peak_gpu is not None else None,
                    "vram_usage": round(state.vram_usage, 1) if state.vram_usage is not None else None,
                    "peak_vram": round(state.peak_vram, 1) if state.peak_vram is not None else None,
                },
            ))

            # Save logs to competition directory
            await self._save_competitor_logs(competitor_name, state, sandbox)

        return state

    async def _save_competitor_logs(
        self,
        competitor_name: str,
        state: CompetitorState,
        sandbox: Sandbox,
    ):
        """Save competitor reasoning and code to log files."""
        comp_dir = WORKSPACES_DIR / self.competition_id
        log_dir = comp_dir / "logs" / competitor_name.replace(" ", "_").lower()
        log_dir.mkdir(parents=True, exist_ok=True)

        # Save full reasoning log
        reasoning_file = log_dir / "reasoning.md"
        with open(reasoning_file, "w") as f:
            f.write(f"# {competitor_name} - Reasoning Log\n\n")
            f.write(f"**Model:** {state.model.model_id}\n")
            f.write(f"**Status:** {state.status.value}\n")
            f.write(f"**Score:** {state.score}\n")
            f.write(f"**Iterations:** {state.iterations}\n")
            if state.verification:
                f.write(f"**Accuracy:** {state.verification.accuracy * 100:.1f}%\n")
            f.write("\n---\n\n")

            for i, reasoning in enumerate(state.reasoning_log):
                f.write(f"## Iteration {i + 1}\n\n")
                f.write(reasoning)
                f.write("\n\n---\n\n")

        # Save code blocks
        code_file = log_dir / "code_blocks.md"
        with open(code_file, "w") as f:
            f.write(f"# {competitor_name} - Code Blocks\n\n")

            for i, block in enumerate(state.code_blocks):
                f.write(f"## Block {i + 1} ({block.get('language', 'unknown')})\n\n")
                f.write(f"```{block.get('language', '')}\n")
                f.write(block["code"])
                f.write("\n```\n\n")

        # Save agents created
        agents_file = log_dir / "agents.md"
        with open(agents_file, "w") as f:
            f.write(f"# {competitor_name} - AI Agents Created\n\n")
            f.write(f"**Total Agents:** {len(state.agents_created)}\n\n")

            for i, agent in enumerate(state.agents_created):
                f.write(f"## Agent {i + 1}: {agent.name}\n\n")
                f.write(f"**Created in Iteration:** {agent.iteration}\n")
                f.write(f"**Created At:** {agent.created_at.isoformat()}\n\n")
                f.write("### Prompt Given to Agent\n\n")
                f.write("```\n")
                f.write(agent.prompt)
                f.write("\n```\n\n")
                if agent.explanation:
                    f.write("### Why This Prompt? (Orchestrator's Reasoning)\n\n")
                    f.write("```\n")
                    f.write(agent.explanation)
                    f.write("\n```\n\n")
                if agent.reasoning:
                    f.write("### Agent's Reasoning/Response\n\n")
                    f.write("```\n")
                    f.write(agent.reasoning)
                    f.write("\n```\n\n")
                f.write("---\n\n")

    async def run(self) -> dict[str, CompetitorState]:
        """Run the full competition with all competitors in parallel.

        Returns:
            Dictionary mapping competitor names to their final states
        """
        await self.setup()

        self.emit_event(CompetitionEvent(
            event_type="competition_start",
            competitor="system",
            content=f"Starting competition with {len(self.competitors)} competitors",
        ))

        # Run all competitors in parallel
        tasks = [
            self.run_competitor(name)
            for name in self.competitors
        ]

        await asyncio.gather(*tasks)

        # Determine winner
        completed = [
            (name, state)
            for name, state in self.competitors.items()
            if state.status == CompetitorStatus.COMPLETED and state.score is not None
        ]

        if completed:
            winner_name, winner_state = max(completed, key=lambda x: x[1].score)
            self.emit_event(CompetitionEvent(
                event_type="winner",
                competitor=winner_name,
                content=f"Winner: {winner_name} with score {winner_state.score:.2f}",
                metadata={
                    "winner": winner_name,
                    "score": winner_state.score,
                },
            ))

        self.emit_event(CompetitionEvent(
            event_type="competition_end",
            competitor="system",
            content="Competition completed",
            metadata={
                name: {
                    "status": state.status.value,
                    "score": state.score,
                    "accuracy": state.verification.accuracy if state.verification else None,
                }
                for name, state in self.competitors.items()
            },
        ))

        return self.competitors

    async def cleanup(self):
        """Clean up all resources."""
        await self.resource_monitor.stop()
        await self.sandbox_manager.cleanup_all()


async def run_competition(
    config: CompetitionConfig | None = None,
    on_event: Callable[[CompetitionEvent], None] | None = None,
) -> dict[str, CompetitorState]:
    """Convenience function to run a complete competition.

    Args:
        config: Competition configuration
        on_event: Event callback

    Returns:
        Final competitor states
    """
    competition = Competition(config=config, on_event=on_event)

    try:
        return await competition.run()
    finally:
        await competition.cleanup()


if __name__ == "__main__":
    # Test competition with single model
    async def test_competition():
        config = CompetitionConfig(
            competitors=[
                ModelConfig(name="Test Model", model_id="llama3.2"),
            ],
            csv_rows=10,
            max_iterations=10,
            timeout_seconds=120,
        )

        def on_event(event: CompetitionEvent):
            print(f"[{event.competitor}] {event.event_type}: {event.content[:100]}")

        results = await run_competition(config=config, on_event=on_event)

        for name, state in results.items():
            print(f"\n{'=' * 50}")
            print(f"Competitor: {name}")
            print(f"Status: {state.status.value}")
            print(f"Score: {state.score}")
            print(f"Iterations: {state.iterations}")
            if state.verification:
                print(f"Accuracy: {state.verification.accuracy * 100:.1f}%")
            if state.error:
                print(f"Error: {state.error}")

    asyncio.run(test_competition())
