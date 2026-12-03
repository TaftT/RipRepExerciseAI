import pytest

from exerciseai import config, store_mongo
from exerciseai.filters import Injury, make_constraints


def test_translate_maps_every_operator_filters_produce():
    constraints, _ = make_constraints(equipment=["dumbbell"], body_area="lower", injuries=[Injury("knee", "go_easy")])
    out = store_mongo.translate(constraints.where())
    text = repr(out)
    assert "metadata.equipment" in text and "$in" in text and "$ne" in text and "$eq" in text and "$or" in text
    assert "$contains" not in text and "$not_contains" not in text


def test_translate_none_and_plain_equality():
    assert store_mongo.translate(None) is None
    assert store_mongo.translate({"body_part": "core"}) == {"metadata.body_part": {"$eq": "core"}}


def test_translate_rejects_unknown_operator():
    with pytest.raises(ValueError):
        store_mongo.translate({"muscles": {"$regex": "x"}})


def test_index_definition_has_vector_and_all_filter_fields():
    fields = store_mongo.index_definition()["fields"]
    assert fields[0]["type"] == "vector" and fields[0]["similarity"] == "cosine"
    assert {f["path"] for f in fields[1:]} == {f"metadata.{name}" for name in store_mongo.FILTER_FIELDS}


def test_mongo_uri_fills_placeholders_and_quotes(monkeypatch):
    monkeypatch.setenv("MONGODB_URI", "mongodb+srv://<db_username>:<db_password>@c.example.net/?appName=x")
    monkeypatch.setenv("MONGODB_USERNAME", "me")
    monkeypatch.setenv("MONGODB_PASSWORD", "p@ss/word")
    assert config.mongo_uri() == "mongodb+srv://me:p%40ss%2Fword@c.example.net/?appName=x"


def test_mongo_uri_requires_a_value(monkeypatch):
    monkeypatch.delenv("MONGODB_URI", raising=False)
    with pytest.raises(RuntimeError):
        config.mongo_uri()
