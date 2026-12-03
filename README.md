# Content Engine

A tool for planning a YouTube channel. It finds video ideas that are already proving popular in the channel's subject, and turns the one I pick into a brief I can record from.

Without it, choosing what to make is guesswork, and the research behind each video (what viewers ask, what the best examples did) takes hours by hand.

## What it does

- **Finds ideas.** It searches YouTube by topic and checks a list of chosen creators. Each video is scored on how far it beat its own channel's usual views, allowing for age, and on how often people search for the subject.
- **Researches the chosen idea.** It reads the transcripts and comments of the strongest examples and related videos, to find what viewers ask and complain about.
- **Writes the brief** into Notion (a notes and database app): the angle, why it should work, the format, a beat-by-beat recording guide, title options, thumbnail ideas, a description, cut points for short clips and LinkedIn post drafts.
- **Helps finish the script and thumbnail** in a local web page, step by step.
- **Keeps a reading feed.** New articles and videos from a list of trusted sources, sorted into topics, as a web page and an RSS feed. A monthly check flags sources that have gone quiet or broken.

## How it's built

Python with a Flask web app. YouTube data through yt-dlp and public channel feeds, YouTube's search suggestions for demand, Claude for research and writing (OpenAI or Gemini can be swapped in per stage), the Notion API for briefs and Pillow for thumbnail drafts.

## How to run it

```bash
python -m venv venv
venv/Scripts/python -m pip install -r requirements.txt
cp config/.env.example config/.env   # add NOTION_TOKEN, NOTION_CONTENT_DB, ANTHROPIC_API_KEY
python -m src mine
```
