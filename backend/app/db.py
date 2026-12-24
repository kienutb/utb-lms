from sqlalchemy import URL, create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    pass


def make_engine(directory):
    engine = create_engine(
        URL.create("sqlite", database=str(directory / "utb_lms.db")),
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, record):
        connection.execute("PRAGMA foreign_keys = ON")

    return engine


engine = make_engine(settings.data_dir)
SessionLocal = sessionmaker(bind=engine)


def init_db():
    from . import models  # noqa: F401

    settings.data_dir.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(engine)


def get_db():
    with SessionLocal() as session:
        yield session
