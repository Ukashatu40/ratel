"""Models: the tables of the network page (ADR 0014). Imported here so Alembic sees them."""

from app.network_watch.models.reports import NetworkEnb, NetworkReport

__all__ = ["NetworkEnb", "NetworkReport"]
