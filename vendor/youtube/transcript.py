"""Extract and format video transcripts with script-study structure.

Primary: youtube-transcript-api (lightweight, less likely to 429).

Formats transcripts into time-stamped sections so you can study
the structure: hook, body sections, pacing, and flow.
"""

import logging
import re

from youtube_transcript_api import YouTubeTranscriptApi

logger = logging.getLogger(__name__)

# How long each section should be (seconds)
SECTION_LENGTH = 120
# Hook section covers the first N seconds
HOOK_LENGTH = 30


def _seconds_to_timestamp(seconds):
    """Convert seconds to M:SS or H:MM:SS format."""
    seconds = int(seconds)
    if seconds >= 3600:
        h = seconds // 3600
        m = (seconds % 3600) // 60
        s = seconds % 60
        return f"{h}:{m:02d}:{s:02d}"
    m = seconds // 60
    s = seconds % 60
    return f"{m}:{s:02d}"


class TranscriptExtractor:
    """Extracts and formats YouTube video transcripts."""

    def __init__(self, client=None):
        self.client = client
        self._api = YouTubeTranscriptApi()

    def get_transcript(self, video_id, max_duration=3600):
        """
        Extract transcript using youtube-transcript-api.

        Args:
            video_id: YouTube video ID
            max_duration: Skip videos longer than this (seconds). Default 1 hour.

        Returns formatted transcript string, or None if unavailable.
        """
        try:
            transcript_list = self._api.fetch(video_id, languages=["en"])
            segments = list(transcript_list)

            if not segments:
                return None

            # Skip very long videos (user doesn't need 3-hour lecture transcripts)
            video_length = segments[-1].start + segments[-1].duration
            if video_length > max_duration:
                logger.info(f"  Skipping transcript — video is {video_length/60:.0f} min (>{max_duration/60:.0f} min limit)")
                return None

            return self._format_segments(segments, video_length)

        except Exception as e:
            err_str = str(e)
            if "disabled" in err_str.lower() or "no transcript" in err_str.lower():
                logger.debug(f"No transcript for {video_id}: {e}")
            else:
                logger.warning(f"Transcript fetch failed for {video_id}: {e}")

        return None

    def _clean_text(self, text):
        """Clean auto-caption artifacts from a text segment."""
        text = text.replace("\n", " ")
        text = re.sub(r"\[(?:Music|Applause|Laughter|Cheering)\]", "", text, flags=re.IGNORECASE)
        # Remove music note characters
        text = re.sub(r"[♪♫]", "", text)
        text = re.sub(r"\s+", " ", text).strip()
        return text

    def _format_segments(self, segments, video_length):
        """
        Format transcript segments into time-stamped sections.

        Structure:
        - HOOK (0:00 - 0:30) — the opening that grabbed attention
        - Sections every ~2 minutes with timestamps
        - Clean paragraph breaks at natural speech pauses
        """
        if not segments:
            return None

        # Build section boundaries
        boundaries = []

        # Hook section
        boundaries.append(("HOOK", 0, HOOK_LENGTH))

        # Body sections every SECTION_LENGTH seconds
        t = HOOK_LENGTH
        while t < video_length:
            end = min(t + SECTION_LENGTH, video_length)
            label = f"{_seconds_to_timestamp(t)} – {_seconds_to_timestamp(end)}"
            boundaries.append((label, t, end))
            t = end

        # Assign segments to sections
        output_parts = []

        for label, start, end in boundaries:
            section_segs = [
                s for s in segments
                if s.start >= start and s.start < end
            ]

            if not section_segs:
                continue

            # Build text with paragraph breaks at speech pauses
            paragraphs = []
            current_para = []

            for i, seg in enumerate(section_segs):
                text = self._clean_text(seg.text)
                if not text:
                    continue

                # Detect natural pauses: gap > 1.5s between segments = new paragraph
                if i > 0 and current_para:
                    prev = section_segs[i - 1]
                    gap = seg.start - (prev.start + prev.duration)
                    if gap > 1.5:
                        paragraphs.append(" ".join(current_para))
                        current_para = []

                current_para.append(text)

            if current_para:
                paragraphs.append(" ".join(current_para))

            # Skip sections that are just empty after cleaning
            section_text = "\n\n".join(p for p in paragraphs if p.strip())
            if not section_text.strip():
                continue

            output_parts.append(f"[{label}]\n{section_text}")

        result = "\n\n---\n\n".join(output_parts)

        if not result or len(result) < 20:
            return None

        return result
