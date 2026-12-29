"""Settings, read from environment variables (or a .env file); .env.example lists them."""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "nba-model"
    log_level: str = "INFO"
    # The SQLite store, the archetype meta, the raw pull cache and the browser profile (never in git).
    data_dir: Path = ROOT / "data"
    # The live service's own folder. Only its container may serve it; a dev server that is pointed at it stops.
    live_dir: Path = Path.home() / "lab/services/nba-model/data"
    # The Odds API key, for the Best bets lines (live: from ~/lab/secrets/odds-api.env). Empty: no lines.
    odds_api_key: str = ""
    # Which lines are saved just before each game: off, all, value, mixed or budget (app/bets/closing.py),
    # and for budget, the most credits a night. No automatic save goes below the floor: it is for the owner's taps.
    closing_lines: str = "mixed"
    closing_daily: int = 12
    credits_floor: int = 60
    # Look for injury news in the background (app/injuries/watch.py). Only the live image turns it on (Dockerfile):
    # the limits on asking are kept in the store, so a copy with its own store would ask on top of them.
    news_check: bool = False
    # Save nine more books' lines on pulls that DraftKings alone would cost as much for (app/bets/feed.py).
    more_books: bool = True
    # The Chromium the NBA.com pulls drive. Only some builds pass Akamai (see app/ingest/nba_official.py);
    # empty uses Playwright's own (`uv run --group ingest playwright install chromium`).
    chrome_path: str = ""


settings = Settings()
