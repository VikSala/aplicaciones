from sqlalchemy import create_engine
from sqlalchemy.engine import URL
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from app.config import settings

def database_dsn(config=settings):
    """Construct SQLAlchemy URL without interpolating the unescaped password."""
    if config.db_host:
        return URL.create(
            "postgresql+psycopg2", username=config.db_user,
            password=config.db_password, host=config.db_host,
            port=config.db_port, database=config.db_name,
        )
    # Legacy DATABASE_URL remains supported for external installations and tests.
    return config.database_url


url = database_dsn()
kwargs = {"connect_args": {"check_same_thread": False}} if str(url).startswith("sqlite") else {"pool_pre_ping": True}
engine = create_engine(url, **kwargs)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def init_db() -> None:
    from app import models  # noqa: F401
    Base.metadata.create_all(bind=engine)


def get_db():
    with SessionLocal() as db:
        yield db
