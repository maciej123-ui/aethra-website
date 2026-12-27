"""One short PostgreSQL transaction per API request, compatible with Neon's pooler."""
from dataclasses import dataclass, field
from urllib.parse import urlsplit


class Record(dict):
    """Match the named and positional reads used by the SQLite code."""

    def __getitem__(self, key):
        if isinstance(key, (int, slice)):
            return tuple(self.values())[key]
        return super().__getitem__(key)


def records(cursor):
    names = [col.name for col in cursor.description] if cursor.description else []
    return lambda values: Record(zip(names, values))


class Connection:
    def __init__(self, raw):
        self.raw = raw

    def execute(self, query, args=()):
        # Only application-owned statements use qmark placeholders. Values are
        # always bound by the driver, never formatted into the statement.
        return self.raw.execute(query.replace("?", "%s"), args)

    def __enter__(self):
        self.raw.__enter__()
        self.raw.execute("SET TRANSACTION ISOLATION LEVEL SERIALIZABLE")
        self.raw.execute("SET LOCAL search_path TO pg_catalog, aethra")
        self.raw.execute("SET LOCAL statement_timeout = '8s'")
        self.raw.execute("SET LOCAL lock_timeout = '3s'")
        return self

    def __exit__(self, *exc):
        return self.raw.__exit__(*exc)

    def commit(self):
        self.raw.commit()

    def close(self):
        self.raw.close()


@dataclass(frozen=True)
class Postgres:
    url: str = field(repr=False)
    local_test: bool = False

    def __post_init__(self):
        parsed = urlsplit(self.url)
        if parsed.scheme not in ("postgres", "postgresql") or not parsed.hostname:
            raise ValueError("Invalid PostgreSQL connection URL")
        if self.local_test and (parsed.hostname != "127.0.0.1" or parsed.path != "/aethra_ci"
                                or parsed.query or parsed.fragment):
            raise ValueError("Only the disposable loopback test database is allowed")

    def connect(self):
        import certifi
        import psycopg
        # Override weaker sslmode defaults in provider-generated URLs.
        tls = {"sslmode": "disable"} if self.local_test else {
            "sslmode": "verify-full", "sslrootcert": certifi.where(),
            "ssl_min_protocol_version": "TLSv1.3",
        }
        raw = psycopg.connect(self.url, row_factory=records, prepare_threshold=None,
                              connect_timeout=6, **tls)
        return Connection(raw)

    @staticmethod
    def retryable(exc):
        # A concurrent first insert (e.g. the next audit ordinal) can report
        # a uniqueness violation instead of a serialization failure.
        return getattr(exc, "sqlstate", None) in ("40001", "40P01", "23505", "55P03")
