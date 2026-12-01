"""Estimate remaining batch time from recent completed tracks."""
from collections import deque
import math
import time


class DownloadETA:
	def __init__(self, total: int, *, clock=time.monotonic):
		self.total = max(0, total)
		self.completed = 0
		self.clock = clock
		self.last_completed = clock()
		self.samples = deque(maxlen=8)

	def update(self, completed: int, total: int) -> None:
		self.total = max(0, total)
		completed = min(self.total, max(self.completed, completed))
		if completed > self.completed:
			now = self.clock()
			self.samples.append(max(0.1, (now - self.last_completed) / (completed - self.completed)))
			self.last_completed = now
			self.completed = completed

	def text(self) -> str:
		remaining = self.total - self.completed
		if remaining <= 0:
			return "Finishing playlist files…"
		if not self.samples:
			return "Time remaining: estimating after the first track…"
		# Recent tracks carry more weight so changing speeds show up promptly.
		average = sum((i + 1) * value for i, value in enumerate(self.samples)) / sum(range(1, len(self.samples) + 1))
		age = max(0, self.clock() - self.last_completed)
		# A stalled track must not make the estimate count down to zero.
		seconds = max(average, age) * (remaining - 1) + max(1, average - age)
		minutes = max(1, math.ceil(seconds / 60))
		if seconds < 60:
			label = "less than a minute"
		elif minutes < 60:
			label = f"about {minutes} min"
		else:
			hours, minutes = divmod(minutes, 60)
			label = f"about {hours} hr {minutes} min"
		return f"Time remaining: {label}" + (" — slower than recent tracks" if age > average * 1.5 else "")

	def clock_text(self) -> str:
		if not self.samples or self.completed >= self.total:
			return "--:--:--"
		average = sum((i + 1) * value for i, value in enumerate(self.samples)) / sum(range(1, len(self.samples) + 1))
		age = max(0, self.clock() - self.last_completed)
		seconds = math.ceil(max(average, age) * (self.total - self.completed - 1) + max(1, average - age))
		hours, seconds = divmod(seconds, 3600)
		minutes, seconds = divmod(seconds, 60)
		return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
