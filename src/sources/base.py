"""Common interface every Listen source implements.

A source turns seeds into Candidates, each carrying a `signal_score` in [0,1] that it
normalized from its own raw metric (YouTube outlier ratio, Reddit upvotes vs baseline,
news momentum, LinkedIn engagement). Stage 2 blends them on that one scale.
"""

from abc import ABC, abstractmethod


class Source(ABC):
    name = "base"

    @abstractmethod
    def fetch(self, seeds, limit_seeds=None):
        """Return a list[Candidate] for this source's seed group."""
        raise NotImplementedError
