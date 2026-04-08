"""
FastAPI dependency injection providers.
All service/DB dependencies go through Depends() for testability.
"""

from app.config.settings import Settings, get_settings
from app.db.database import get_db_session


def get_app_settings() -> Settings:
    """Provide settings as a dependency."""
    return get_settings()


# Re-export get_db_session under the canonical name used by endpoints
get_db = get_db_session
