# utils/database.py
from pymongo import MongoClient
from pymongo.uri_parser import parse_uri


class Mongo:
    """Holds the MongoClient. Models use `mongo.db` (same as Flask-PyMongo did)."""

    def __init__(self):
        self.cx = None
        self.db = None

    def init(self, uri: str):
        self.cx = MongoClient(uri, connect=False)
        db_name = parse_uri(uri).get("database")
        self.db = self.cx[db_name] if db_name else None

    def close(self):
        if self.cx is not None:
            self.cx.close()


mongo = Mongo()
