"""CLI entry point for the Olympic LLM Competition."""
import argparse
import asyncio
import sys
from pathlib import Path

from .config import WORKSPACES_DIR, CompetitionConfig, ModelConfig, get_available_models
from .data_generator import generate_financial_csv
from .orchestrator import CompetitionEvent, run_competition
from .websocket_server import run_server


def cmd_generate(args):
    """Generate test CSV data."""
    output = Path(args.output)
    generate_financial_csv(output, num_rows=args.rows, seed=args.seed)
    print(f"Generated {args.rows} rows of financial data to: {output}")


def cmd_server(args):
    """Run the WebSocket server."""
    print("=" * 60)
    print("ORCHESTRATOR AGENT PROMPTING CONTEST")
    print("=" * 60)
    print(f"Starting server on {args.host}:{args.port}")
    print(f"Dashboard URL: http://{args.host}:{args.port}")
    print(f"API docs: http://{args.host}:{args.port}/docs")
    print("=" * 60)
    run_server(host=args.host, port=args.port)


def cmd_run(args):
    """Run the contest from the command line."""
    # Parse competitors
    # Format: "model:tag" (use model ID as name for transparency)
    competitors = []
    if args.models:
        for model_spec in args.models:
            if "=" in model_spec:
                # Format: "Name=model:tag" - but we prefer just using model ID
                _, model_id = model_spec.split("=", 1)
            else:
                model_id = model_spec

            competitors.append(ModelConfig(
                name=model_id,  # Use model ID as name
                model_id=model_id,
                ollama_host=args.ollama_host,
            ))
    else:
        # Auto-detect available models from Ollama
        competitors = get_available_models(args.ollama_host)

    config = CompetitionConfig(
        competitors=competitors,
        csv_rows=args.rows,
        max_iterations=args.max_iterations,
        timeout_seconds=args.timeout,
    )

    print("=" * 60)
    print("ORCHESTRATOR AGENT PROMPTING CONTEST")
    print("=" * 60)
    print(f"Competitors: {[c.model_id for c in competitors]}")
    print(f"CSV Rows: {config.csv_rows}")
    print(f"Max Iterations: {config.max_iterations}")
    print(f"Timeout: {config.timeout_seconds}s")
    print("=" * 60)

    def on_event(event: CompetitionEvent):
        """Print events to console."""
        if event.event_type == "reasoning":
            # Stream reasoning character by character
            print(event.content, end="", flush=True)
        elif event.event_type in ("start", "complete", "competition_start", "competition_end", "winner"):
            print(f"\n[{event.competitor}] {event.event_type.upper()}: {event.content}")
        elif event.event_type == "iteration":
            print(f"\n--- {event.competitor}: {event.content} ---")
        elif event.event_type == "code_execution":
            print(f"\n[{event.competitor}] Executing Python code...")
        elif event.event_type == "output_detected":
            print(f"\n[{event.competitor}] {event.content}")
        elif event.event_type == "agent_created":
            # Show agent creation with explanation
            agent_name = event.metadata.get("agent_name", "Unknown")
            explanation = event.metadata.get("agent_explanation", "")
            print(f"\n[{event.competitor}] Created agent: {agent_name}")
            if explanation:
                print(f"  Prompt Explanation: {explanation[:200]}...")
        elif args.verbose:
            print(f"[{event.competitor}] {event.event_type}: {event.content[:100]}")

    async def run():
        results = await run_competition(config=config, on_event=on_event)

        print("\n" + "=" * 60)
        print("FINAL RESULTS")
        print("=" * 60)

        for name, state in sorted(
            results.items(),
            key=lambda x: x[1].score or 0,
            reverse=True,
        ):
            print(f"\n{name}:")
            print(f"  Status: {state.status.value}")
            print(f"  Score: {state.score:.2f}" if state.score else "  Score: N/A")
            if state.verification:
                print(f"  Accuracy: {state.verification.accuracy * 100:.1f}%")
            print(f"  Iterations: {state.iterations}")
            if state.start_time and state.end_time:
                duration = state.end_time - state.start_time
                print(f"  Duration: {duration:.1f}s")
            if state.error:
                print(f"  Error: {state.error}")

        # Determine winner
        completed = [
            (name, state)
            for name, state in results.items()
            if state.score is not None
        ]

        if completed:
            winner_name, winner_state = max(completed, key=lambda x: x[1].score)
            print(f"\n{'=' * 60}")
            print(f"WINNER: {winner_name} with score {winner_state.score:.2f}")
            print("=" * 60)

    asyncio.run(run())


def cmd_clean(args):
    """Clean up workspace directories."""
    if WORKSPACES_DIR.exists():
        import shutil
        shutil.rmtree(WORKSPACES_DIR)
        print(f"Cleaned up: {WORKSPACES_DIR}")
    else:
        print("No workspaces to clean")


def main():
    """Main CLI entry point."""
    parser = argparse.ArgumentParser(
        prog="olympics",
        description="Orchestrator Agent Prompting Contest - LLMs compete by crafting prompts for single-task AI agents",
    )
    subparsers = parser.add_subparsers(dest="command", help="Commands")

    # Generate command
    gen_parser = subparsers.add_parser("generate", help="Generate test CSV data")
    gen_parser.add_argument(
        "-o", "--output",
        default="test_data.csv",
        help="Output file path (default: test_data.csv)",
    )
    gen_parser.add_argument(
        "-r", "--rows",
        type=int,
        default=100,
        help="Number of rows to generate (default: 100)",
    )
    gen_parser.add_argument(
        "-s", "--seed",
        type=int,
        default=42,
        help="Random seed (default: 42)",
    )

    # Server command
    server_parser = subparsers.add_parser("server", help="Run the WebSocket server")
    server_parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host to bind to (default: 127.0.0.1; use 0.0.0.0 to expose on the network)",
    )
    server_parser.add_argument(
        "-p", "--port",
        type=int,
        default=8000,
        help="Port to bind to (default: 8000)",
    )

    # Run command
    run_parser = subparsers.add_parser("run", help="Run a competition")
    run_parser.add_argument(
        "-m", "--models",
        nargs="+",
        help="Model specifications (e.g., 'Name=model:tag' or just 'model:tag')",
    )
    run_parser.add_argument(
        "--ollama-host",
        default="http://localhost:11434",
        help="Ollama host URL (default: http://localhost:11434)",
    )
    run_parser.add_argument(
        "-r", "--rows",
        type=int,
        default=100,
        help="Number of CSV rows (default: 100)",
    )
    run_parser.add_argument(
        "-i", "--max-iterations",
        type=int,
        default=50,
        help="Maximum iterations per model (default: 50)",
    )
    run_parser.add_argument(
        "-t", "--timeout",
        type=int,
        default=600,
        help="Timeout in seconds (default: 600)",
    )
    run_parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Verbose output",
    )

    # Clean command
    subparsers.add_parser("clean", help="Clean up workspaces")

    args = parser.parse_args()

    if args.command == "generate":
        cmd_generate(args)
    elif args.command == "server":
        cmd_server(args)
    elif args.command == "run":
        cmd_run(args)
    elif args.command == "clean":
        cmd_clean(args)
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
