"""The list-shaped endpoint must not materialize the entire production inventory."""
import os
from pathlib import Path
import sys
import unittest

os.environ["DATABASE_URL"] = "sqlite://"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import MetaData, create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateTable

from database import get_db
from models import Listing
from routers.listings import router


class ListingsBoundsTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool,
        )
        self.addCleanup(self.engine.dispose)
        table = Listing.__table__.to_metadata(MetaData())
        for column in Listing.__mapper__.columns:
            table.c[column.name].type = column.type
        with self.engine.begin() as connection:
            connection.execute(CreateTable(table))
        with Session(self.engine) as db:
            db.add_all(Listing(id=i, brand="Audi" if i <= 105 else "BMW", model="Test")
                       for i in range(1, 111))
            db.commit()
        self.statements = []
        event.listen(self.engine, "before_cursor_execute",
                     lambda conn, cursor, statement, *args: self.statements.append(statement))
        app = FastAPI()
        app.include_router(router)

        def test_db():
            with Session(self.engine) as db:
                yield db

        app.dependency_overrides[get_db] = test_db
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def test_default_list_is_bounded_in_sql(self):
        response = self.client.get("/listings")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(len(response.json()), 100)
        selects = [sql.upper() for sql in self.statements if sql.lstrip().upper().startswith("SELECT")]
        self.assertTrue(selects)
        self.assertTrue(all("LIMIT" in sql for sql in selects))

    def test_offset_and_filters_are_applied_before_limit(self):
        response = self.client.get("/listings?brand=Audi&offset=100&limit=10")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([item["id"] for item in response.json()], list(range(101, 106)))
        empty = self.client.get("/listings?offset=110&limit=1")
        self.assertEqual(empty.json(), [])

    def test_invalid_or_excessive_limits_are_rejected(self):
        for query in ("limit=0", "limit=101", "offset=-1"):
            with self.subTest(query=query):
                self.assertEqual(self.client.get(f"/listings?{query}").status_code, 422)
