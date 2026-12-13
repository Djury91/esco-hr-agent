"""`ollama_schema`: every `$ref` inlined (T-03, AC-10)."""

import json
from typing import Annotated, Literal

import pytest
from pydantic import BaseModel, Field

from esco_hr_agent.llm.schema import RecursiveSchemaError, ollama_schema


class Inner(BaseModel):
    value: int


class Middle(BaseModel):
    inner: Inner
    inners: list[Inner]


class Outer(BaseModel):
    middle: Middle = Field(description="the middle part")
    maybe: Inner | None = None


class Tree(BaseModel):
    children: list["Tree"]


def test_nested_model_has_no_ref_and_no_defs() -> None:
    schema = ollama_schema(Outer)

    assert "$defs" not in schema
    assert "$ref" not in json.dumps(schema)
    inner = schema["properties"]["middle"]["properties"]["inner"]
    assert inner["properties"]["value"]["type"] == "integer"
    assert schema["properties"]["middle"]["properties"]["inners"]["items"] == inner


def test_sibling_keys_next_to_a_ref_survive() -> None:
    schema = ollama_schema(Outer)

    middle = schema["properties"]["middle"]
    assert middle["description"] == "the middle part"
    assert middle["type"] == "object"


def test_model_without_refs_is_unchanged() -> None:
    assert ollama_schema(Inner) == Inner.model_json_schema()


def test_the_model_schema_is_not_mutated() -> None:
    before = json.dumps(Outer.model_json_schema())

    ollama_schema(Outer)

    assert json.dumps(Outer.model_json_schema()) == before


def test_recursive_model_raises_instead_of_looping() -> None:
    with pytest.raises(RecursiveSchemaError, match="Tree"):
        ollama_schema(Tree)


class Cat(BaseModel):
    kind: Literal["cat"]


class Dog(BaseModel):
    kind: Literal["dog"]


class Owner(BaseModel):
    pet: Annotated[Cat | Dog, Field(discriminator="kind")]
    discriminator: str


def test_a_discriminated_union_leaves_no_reference_behind() -> None:
    schema = ollama_schema(Owner)

    assert "$defs" not in json.dumps(schema)
    assert len(schema["properties"]["pet"]["oneOf"]) == 2
    assert schema["properties"]["discriminator"]["type"] == "string"
