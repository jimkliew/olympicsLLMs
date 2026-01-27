"""Resource monitoring for CPU/GPU metrics during inference."""
import asyncio
import os
import time
from dataclasses import dataclass, field
from typing import Callable

try:
    import psutil
    PSUTIL_AVAILABLE = True
except ImportError:
    PSUTIL_AVAILABLE = False

try:
    import pynvml
    pynvml.nvmlInit()
    PYNVML_AVAILABLE = True
except (ImportError, Exception):
    PYNVML_AVAILABLE = False


@dataclass
class ResourceSnapshot:
    """Point-in-time resource metrics."""
    timestamp: float
    cpu_percent: float
    memory_percent: float
    gpu_percent: float | None = None
    gpu_memory_percent: float | None = None


@dataclass
class CompetitorMetrics:
    """Aggregated resource metrics for a competitor."""
    cpu_usage: float = 0.0  # Average CPU usage during inference
    gpu_usage: float | None = None  # Average GPU usage during inference
    peak_cpu: float = 0.0  # Peak CPU usage
    peak_gpu: float | None = None  # Peak GPU usage
    memory_usage: float = 0.0  # Average memory usage
    peak_memory: float = 0.0  # Peak memory usage
    vram_usage: float | None = None  # Average VRAM usage during inference
    peak_vram: float | None = None  # Peak VRAM usage
    sample_count: int = 0

    def to_dict(self) -> dict:
        """Convert to dictionary for serialization."""
        return {
            "cpu_usage": round(self.cpu_usage, 1),
            "gpu_usage": round(self.gpu_usage, 1) if self.gpu_usage is not None else None,
            "peak_cpu": round(self.peak_cpu, 1),
            "peak_gpu": round(self.peak_gpu, 1) if self.peak_gpu is not None else None,
            "memory_usage": round(self.memory_usage, 1),
            "peak_memory": round(self.peak_memory, 1),
            "vram_usage": round(self.vram_usage, 1) if self.vram_usage is not None else None,
            "peak_vram": round(self.peak_vram, 1) if self.peak_vram is not None else None,
        }


class ResourceMonitor:
    """Background resource monitoring during inference.

    Samples system metrics at regular intervals and tracks
    per-competitor resource usage.
    """

    def __init__(
        self,
        sample_interval: float = 0.5,
        on_metrics: Callable[[str, ResourceSnapshot], None] | None = None,
    ):
        """Initialize the resource monitor.

        Args:
            sample_interval: Seconds between samples (default 500ms)
            on_metrics: Callback for each sample (competitor_name, snapshot)
        """
        self.sample_interval = sample_interval
        self.on_metrics = on_metrics
        self._active_competitors: dict[str, CompetitorMetrics] = {}
        self._snapshots: dict[str, list[ResourceSnapshot]] = {}
        self._monitoring_task: asyncio.Task | None = None
        self._running = False
        self._lock = asyncio.Lock()

        # Track GPU device if available
        self._gpu_handle = None
        if PYNVML_AVAILABLE:
            try:
                self._gpu_handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            except Exception:
                pass

    def _get_cpu_percent(self) -> float:
        """Get current CPU usage percentage."""
        if not PSUTIL_AVAILABLE:
            return 0.0
        try:
            return psutil.cpu_percent(interval=None)
        except Exception:
            return 0.0

    def _get_memory_percent(self) -> float:
        """Get current memory usage percentage."""
        if not PSUTIL_AVAILABLE:
            return 0.0
        try:
            return psutil.virtual_memory().percent
        except Exception:
            return 0.0

    def _get_gpu_percent(self) -> float | None:
        """Get current GPU utilization percentage."""
        if not PYNVML_AVAILABLE or self._gpu_handle is None:
            return None
        try:
            util = pynvml.nvmlDeviceGetUtilizationRates(self._gpu_handle)
            return float(util.gpu)
        except Exception:
            return None

    def _get_gpu_memory_percent(self) -> float | None:
        """Get current GPU memory usage percentage."""
        if not PYNVML_AVAILABLE or self._gpu_handle is None:
            return None
        try:
            mem_info = pynvml.nvmlDeviceGetMemoryInfo(self._gpu_handle)
            return (mem_info.used / mem_info.total) * 100
        except Exception:
            return None

    def _take_snapshot(self) -> ResourceSnapshot:
        """Take a point-in-time resource snapshot."""
        return ResourceSnapshot(
            timestamp=time.time(),
            cpu_percent=self._get_cpu_percent(),
            memory_percent=self._get_memory_percent(),
            gpu_percent=self._get_gpu_percent(),
            gpu_memory_percent=self._get_gpu_memory_percent(),
        )

    async def _monitoring_loop(self):
        """Background loop that samples metrics."""
        # Prime the CPU measurement (first call returns 0)
        if PSUTIL_AVAILABLE:
            psutil.cpu_percent(interval=None)

        while self._running:
            async with self._lock:
                active_names = list(self._active_competitors.keys())

            if active_names:
                snapshot = self._take_snapshot()

                # Attribute resources to active competitors
                # If multiple competitors are active, split GPU proportionally
                num_active = len(active_names)

                async with self._lock:
                    for name in active_names:
                        if name not in self._snapshots:
                            self._snapshots[name] = []
                        self._snapshots[name].append(snapshot)

                        metrics = self._active_competitors[name]
                        metrics.sample_count += 1

                        # Update running averages
                        n = metrics.sample_count
                        metrics.cpu_usage = ((n - 1) * metrics.cpu_usage + snapshot.cpu_percent) / n
                        metrics.memory_usage = ((n - 1) * metrics.memory_usage + snapshot.memory_percent) / n

                        # Track peaks
                        metrics.peak_cpu = max(metrics.peak_cpu, snapshot.cpu_percent)
                        metrics.peak_memory = max(metrics.peak_memory, snapshot.memory_percent)

                        # GPU metrics (split among active competitors)
                        if snapshot.gpu_percent is not None:
                            gpu_share = snapshot.gpu_percent / num_active
                            if metrics.gpu_usage is None:
                                metrics.gpu_usage = gpu_share
                            else:
                                metrics.gpu_usage = ((n - 1) * metrics.gpu_usage + gpu_share) / n

                            if metrics.peak_gpu is None:
                                metrics.peak_gpu = snapshot.gpu_percent
                            else:
                                metrics.peak_gpu = max(metrics.peak_gpu, snapshot.gpu_percent)

                        # VRAM metrics
                        if snapshot.gpu_memory_percent is not None:
                            if metrics.vram_usage is None:
                                metrics.vram_usage = snapshot.gpu_memory_percent
                            else:
                                metrics.vram_usage = ((n - 1) * metrics.vram_usage + snapshot.gpu_memory_percent) / n

                            if metrics.peak_vram is None:
                                metrics.peak_vram = snapshot.gpu_memory_percent
                            else:
                                metrics.peak_vram = max(metrics.peak_vram, snapshot.gpu_memory_percent)

                        # Callback for real-time updates
                        if self.on_metrics:
                            self.on_metrics(name, snapshot)

            await asyncio.sleep(self.sample_interval)

    async def start(self):
        """Start the monitoring background task."""
        if self._running:
            return
        self._running = True
        self._monitoring_task = asyncio.create_task(self._monitoring_loop())

    async def stop(self):
        """Stop the monitoring background task."""
        self._running = False
        if self._monitoring_task:
            self._monitoring_task.cancel()
            try:
                await self._monitoring_task
            except asyncio.CancelledError:
                pass
            self._monitoring_task = None

    async def start_monitoring(self, competitor_name: str):
        """Start monitoring for a specific competitor.

        Args:
            competitor_name: Name of the competitor to monitor
        """
        async with self._lock:
            if competitor_name not in self._active_competitors:
                self._active_competitors[competitor_name] = CompetitorMetrics()
                self._snapshots[competitor_name] = []

        # Ensure monitoring loop is running
        if not self._running:
            await self.start()

    async def stop_monitoring(self, competitor_name: str) -> CompetitorMetrics:
        """Stop monitoring for a specific competitor.

        Args:
            competitor_name: Name of the competitor to stop monitoring

        Returns:
            Final aggregated metrics for the competitor
        """
        async with self._lock:
            metrics = self._active_competitors.pop(competitor_name, CompetitorMetrics())
            self._snapshots.pop(competitor_name, None)

            # Stop the loop if no more active competitors
            if not self._active_competitors and self._running:
                # Schedule stop without blocking
                asyncio.create_task(self._delayed_stop())

            return metrics

    async def _delayed_stop(self):
        """Stop monitoring after a brief delay if still no competitors."""
        await asyncio.sleep(1.0)
        async with self._lock:
            if not self._active_competitors:
                await self.stop()

    async def get_metrics(self, competitor_name: str) -> CompetitorMetrics:
        """Get current metrics for a competitor.

        Args:
            competitor_name: Name of the competitor

        Returns:
            Current aggregated metrics
        """
        async with self._lock:
            return self._active_competitors.get(competitor_name, CompetitorMetrics())

    def get_current_snapshot(self) -> ResourceSnapshot:
        """Get a current resource snapshot (for on-demand checks)."""
        return self._take_snapshot()

    @staticmethod
    def is_gpu_available() -> bool:
        """Check if GPU monitoring is available."""
        return PYNVML_AVAILABLE

    @staticmethod
    def is_cpu_monitoring_available() -> bool:
        """Check if CPU monitoring is available."""
        return PSUTIL_AVAILABLE
