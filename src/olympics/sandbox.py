"""Sandbox environment for isolated model execution."""
import asyncio
import os
import shutil
import tempfile
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


@dataclass
class ExecutionResult:
    """Result of executing code or a command in the sandbox."""
    success: bool
    stdout: str
    stderr: str
    return_code: int
    execution_time: float  # seconds


@dataclass
class SandboxEvent:
    """Event emitted from sandbox execution."""
    event_type: str  # "command", "output", "error", "file_created", "file_modified"
    content: str
    timestamp: datetime = field(default_factory=datetime.now)
    metadata: dict = field(default_factory=dict)


class Sandbox:
    """Isolated execution environment for a competing model.

    Each sandbox has:
    - Its own workspace directory
    - Ability to execute shell commands
    - Ability to write and run Python code
    - File system isolation (can only access its workspace)
    """

    def __init__(
        self,
        sandbox_id: str | None = None,
        base_dir: Path | None = None,
        on_event: Callable[[SandboxEvent], None] | None = None,
    ):
        self.sandbox_id = sandbox_id or str(uuid.uuid4())[:8]
        self.base_dir = base_dir or Path(tempfile.gettempdir()) / "olympics_sandboxes"
        self.workspace = self.base_dir / self.sandbox_id
        self.on_event = on_event
        self._initialized = False

    def emit_event(self, event: SandboxEvent):
        """Emit an event if a callback is registered."""
        if self.on_event:
            self.on_event(event)

    async def initialize(self):
        """Set up the sandbox environment."""
        if self._initialized:
            return

        # Create workspace directory
        self.workspace.mkdir(parents=True, exist_ok=True)

        # Create subdirectories
        (self.workspace / "input").mkdir(exist_ok=True)
        (self.workspace / "output").mkdir(exist_ok=True)
        (self.workspace / "agents").mkdir(exist_ok=True)

        self._initialized = True

        self.emit_event(SandboxEvent(
            event_type="initialized",
            content=f"Sandbox initialized at {self.workspace}",
            metadata={"workspace": str(self.workspace)},
        ))

    async def cleanup(self):
        """Clean up the sandbox environment."""
        if self.workspace.exists():
            shutil.rmtree(self.workspace)

        self.emit_event(SandboxEvent(
            event_type="cleanup",
            content=f"Sandbox cleaned up: {self.workspace}",
        ))

    def get_input_path(self) -> Path:
        """Get the input directory path."""
        return self.workspace / "input"

    def get_output_path(self) -> Path:
        """Get the output directory path."""
        return self.workspace / "output"

    def get_agents_path(self) -> Path:
        """Get the agents directory path."""
        return self.workspace / "agents"

    async def copy_input_file(self, source: Path, filename: str | None = None) -> Path:
        """Copy a file into the sandbox input directory.

        Args:
            source: Source file path
            filename: Optional custom filename (defaults to source filename)

        Returns:
            Path to the copied file in the sandbox
        """
        await self.initialize()

        dest_name = filename or source.name
        dest = self.get_input_path() / dest_name

        shutil.copy2(source, dest)

        self.emit_event(SandboxEvent(
            event_type="file_created",
            content=f"Input file copied: {dest_name}",
            metadata={"path": str(dest), "source": str(source)},
        ))

        return dest

    async def write_file(self, relative_path: str, content: str) -> Path:
        """Write a file to the sandbox.

        Args:
            relative_path: Path relative to workspace
            content: File content

        Returns:
            Absolute path to the written file
        """
        await self.initialize()

        file_path = self.workspace / relative_path
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(content)

        self.emit_event(SandboxEvent(
            event_type="file_created",
            content=f"File written: {relative_path}",
            metadata={"path": str(file_path), "size": len(content)},
        ))

        return file_path

    async def read_file(self, relative_path: str) -> str | None:
        """Read a file from the sandbox.

        Args:
            relative_path: Path relative to workspace

        Returns:
            File content or None if file doesn't exist
        """
        file_path = self.workspace / relative_path

        if not file_path.exists():
            return None

        return file_path.read_text()

    async def list_files(self, relative_path: str = "") -> list[str]:
        """List files in a sandbox directory.

        Args:
            relative_path: Path relative to workspace (empty = workspace root)

        Returns:
            List of file/directory names
        """
        dir_path = self.workspace / relative_path

        if not dir_path.exists():
            return []

        return [p.name for p in dir_path.iterdir()]

    async def execute_command(
        self,
        command: str,
        timeout: float = 60.0,
    ) -> ExecutionResult:
        """Execute a shell command in the sandbox.

        Args:
            command: Shell command to execute
            timeout: Maximum execution time in seconds

        Returns:
            ExecutionResult with stdout, stderr, return code
        """
        await self.initialize()

        self.emit_event(SandboxEvent(
            event_type="command",
            content=command,
            metadata={"timeout": timeout},
        ))

        start_time = asyncio.get_event_loop().time()

        try:
            process = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(self.workspace),
                env={
                    **os.environ,
                    "SANDBOX_ID": self.sandbox_id,
                    "WORKSPACE": str(self.workspace),
                },
            )

            stdout, stderr = await asyncio.wait_for(
                process.communicate(),
                timeout=timeout,
            )

            execution_time = asyncio.get_event_loop().time() - start_time

            result = ExecutionResult(
                success=process.returncode == 0,
                stdout=stdout.decode("utf-8", errors="replace"),
                stderr=stderr.decode("utf-8", errors="replace"),
                return_code=process.returncode or 0,
                execution_time=execution_time,
            )

        except TimeoutError:
            execution_time = asyncio.get_event_loop().time() - start_time
            result = ExecutionResult(
                success=False,
                stdout="",
                stderr=f"Command timed out after {timeout} seconds",
                return_code=-1,
                execution_time=execution_time,
            )

        except Exception as e:
            execution_time = asyncio.get_event_loop().time() - start_time
            result = ExecutionResult(
                success=False,
                stdout="",
                stderr=str(e),
                return_code=-1,
                execution_time=execution_time,
            )

        self.emit_event(SandboxEvent(
            event_type="output" if result.success else "error",
            content=result.stdout or result.stderr,
            metadata={
                "return_code": result.return_code,
                "execution_time": result.execution_time,
            },
        ))

        return result

    async def execute_python(
        self,
        code: str,
        filename: str = "script.py",
        timeout: float = 120.0,
    ) -> ExecutionResult:
        """Execute Python code in the sandbox.

        Args:
            code: Python code to execute
            filename: Name for the script file
            timeout: Maximum execution time in seconds

        Returns:
            ExecutionResult with stdout, stderr, return code
        """
        # Write the code to a file
        script_path = await self.write_file(filename, code)

        self.emit_event(SandboxEvent(
            event_type="code",
            content=code,
            metadata={"filename": filename, "language": "python"},
        ))

        # Execute the script
        return await self.execute_command(f"python3 {script_path}", timeout=timeout)

    async def execute_python_agent(
        self,
        agent_code: str,
        agent_name: str,
        timeout: float = 120.0,
    ) -> ExecutionResult:
        """Execute a Python agent script.

        Args:
            agent_code: Python code for the agent
            agent_name: Name of the agent (used for filename)
            timeout: Maximum execution time

        Returns:
            ExecutionResult
        """
        filename = f"agents/{agent_name}.py"
        return await self.execute_python(agent_code, filename, timeout)


class SandboxManager:
    """Manages multiple sandboxes for the competition."""

    def __init__(self, base_dir: Path | None = None):
        self.base_dir = base_dir or Path(tempfile.gettempdir()) / "olympics_sandboxes"
        self.sandboxes: dict[str, Sandbox] = {}

    async def create_sandbox(
        self,
        sandbox_id: str,
        on_event: Callable[[SandboxEvent], None] | None = None,
    ) -> Sandbox:
        """Create a new isolated sandbox.

        Args:
            sandbox_id: Unique identifier for the sandbox
            on_event: Callback for sandbox events

        Returns:
            Initialized Sandbox instance
        """
        sandbox = Sandbox(
            sandbox_id=sandbox_id,
            base_dir=self.base_dir,
            on_event=on_event,
        )
        await sandbox.initialize()
        self.sandboxes[sandbox_id] = sandbox
        return sandbox

    async def get_sandbox(self, sandbox_id: str) -> Sandbox | None:
        """Get an existing sandbox by ID."""
        return self.sandboxes.get(sandbox_id)

    async def cleanup_all(self):
        """Clean up all sandboxes."""
        for sandbox in self.sandboxes.values():
            await sandbox.cleanup()
        self.sandboxes.clear()

    async def cleanup_sandbox(self, sandbox_id: str):
        """Clean up a specific sandbox."""
        sandbox = self.sandboxes.pop(sandbox_id, None)
        if sandbox:
            await sandbox.cleanup()


async def test_sandbox():
    """Test sandbox functionality."""
    manager = SandboxManager()

    def on_event(event: SandboxEvent):
        print(f"[{event.event_type}] {event.content}")

    sandbox = await manager.create_sandbox("test", on_event=on_event)

    # Test file operations
    await sandbox.write_file("test.txt", "Hello, sandbox!")
    content = await sandbox.read_file("test.txt")
    print(f"Read file: {content}")

    # Test command execution
    result = await sandbox.execute_command("ls -la")
    print(f"Command result:\n{result.stdout}")

    # Test Python execution
    result = await sandbox.execute_python("""
print("Hello from Python!")
import sys
print(f"Python version: {sys.version}")
""")
    print(f"Python result:\n{result.stdout}")

    await manager.cleanup_all()


if __name__ == "__main__":
    asyncio.run(test_sandbox())
