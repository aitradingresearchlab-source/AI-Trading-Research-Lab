from trading_lab.core.hashing import hash_file, hash_obj, stable_json


def test_hash_independent_of_key_order():
    assert hash_obj({"a": 1, "b": [1, 2]}) == hash_obj({"b": [1, 2], "a": 1})
    assert hash_obj({"a": 1}) != hash_obj({"a": 2})


def test_stable_json_canonical():
    assert stable_json({"b": 1, "a": "ç"}) == '{"a":"ç","b":1}'


def test_hash_file(tmp_path):
    p = tmp_path / "x.bin"
    p.write_bytes(b"abc")
    assert hash_file(p) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
