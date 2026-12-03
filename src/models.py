"""Data models passed between pipeline stages."""

from dataclasses import dataclass, field


@dataclass
class Candidate:
    """A single thing surfaced by a source (a video, post, etc.).

    Each source normalizes its own raw metric into `signal_score` in [0,1] so
    Stage 2 can blend candidates from different sources on one scale.
    """
    title: str
    url: str
    source: str            # display name, e.g. "YouTube"
    cluster: str           # one of config scoring.clusters
    signal_score: float    # [0,1]
    video_id: str = ""
    channel_title: str = ""
    view_count: int = 0
    outlier_ratio: float = 0.0
    thumbnail_url: str = ""
    published_at: str = ""
    raw: dict = field(default_factory=dict)


@dataclass
class ScoredTopic:
    """A de-duplicated topic pooled from one or more candidates, with its score."""
    label: str
    fingerprint: str
    cluster: str
    score: float
    signal_score: float
    cluster_weight: float
    members: list = field(default_factory=list)   # list[Candidate], best first

    @property
    def top(self):
        return self.members[0] if self.members else None


@dataclass
class StudyResult:
    """What we learned from studying the top examples of a chosen topic."""
    examples: list = field(default_factory=list)   # [{title, url, channel_title, has_transcript}]
    hook_pattern: str = ""
    structure: str = ""
    title_formula: str = ""
    thumbnail_pattern: str = ""
    saturation: str = ""
    missing_angle: str = ""
    comment_angles: list = field(default_factory=list)   # list[str]
    format_options: list = field(default_factory=list)   # [{format, description, recommend}]
    build_ideas: list = field(default_factory=list)      # [{idea, description, recommend}]


@dataclass
class Package:
    """The finished, ready-to-record content package for one pillar."""
    chosen_angle: str = ""
    angle_rationale: str = ""
    chosen_format: str = ""
    chosen_build: str = ""
    script_guide: str = ""
    titles: list = field(default_factory=list)            # list[str]
    thumbnail_concepts: list = field(default_factory=list)  # list[str]
    description: str = ""
    shorts_cuts: list = field(default_factory=list)       # list[{hook, source_beat, why}]
    linkedin_posts: list = field(default_factory=list)    # list[str]
