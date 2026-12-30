"""The map polls GET /api/corridors and /api/bgp/peerings: their number of
queries must not grow with the fleet."""

import json

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.api.bgp import list_peerings
from app.corridors import corridor_out, import_corridor, list_corridors_out
from app.db import Base
from app.models import Corridor
from app.schemas import CorridorSpec
from tests.test_corridors import SPEC_FILE


@pytest.fixture
def engine(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/bulk.db")
    Base.metadata.create_all(engine)
    return engine


def add_corridor(engine, n):
    with open(SPEC_FILE) as f:
        text = f.read()
    for old, new in (("10.10.1.", f"10.10.{n}."), ("bio", f"b{n}o"), ("BIO", f"B{n}O"), ("mad", f"m{n}d"), ("MAD", f"M{n}D")):
        text = text.replace(old, new)
    # Names built from the city etc. may repeat; the unique keys must not.
    spec = json.loads(text)
    with sessionmaker(engine)() as db:
        import_corridor(db, CorridorSpec.model_validate(spec))
        db.commit()


def count_queries(engine, fn):
    statements = []

    def record(*args):
        statements.append(args[2])

    event.listen(engine, "before_cursor_execute", record)
    try:
        with sessionmaker(engine)() as db:
            result = fn(db)
    finally:
        event.remove(engine, "before_cursor_execute", record)
    return len(statements), result


@pytest.mark.parametrize("endpoint", [list_corridors_out, list_peerings])
def test_query_count_does_not_grow_with_the_fleet(engine, endpoint):
    add_corridor(engine, 1)
    one, first = count_queries(engine, endpoint)
    for n in (2, 3, 4):
        add_corridor(engine, n)
    four, all_rows = count_queries(engine, endpoint)
    assert len(first) > 0 and len(all_rows) == 4 * len(first)
    assert four == one


def test_list_matches_single_corridor_read(engine):
    for n in (1, 2):
        add_corridor(engine, n)
    with sessionmaker(engine)() as db:
        listed = list_corridors_out(db)
        assert [c.model_dump() for c in listed] == [
            corridor_out(db, c).model_dump() for c in db.query(Corridor).order_by(Corridor.id)
        ]
        assert all(c.peering_ids and c.route and c.spans for c in listed)
