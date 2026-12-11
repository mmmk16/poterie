import pytest

from poterie.memory import Memory, MemoryTooLarge


@pytest.fixture
def memory(tmp_path):
    return Memory(tmp_path / "sub" / "memory.md", limit=2200)


def test_read_returns_empty_when_file_is_missing(memory):
    assert memory.read() == ""


def test_write_then_read(memory):
    memory.write("好きな色は青")

    assert memory.read() == "好きな色は青"


def test_exactly_at_limit_is_accepted(memory):
    text = "あ" * 2200

    memory.write(text)

    assert memory.read() == text


def test_over_limit_is_refused_and_file_is_unchanged(memory):
    memory.write("元の内容")

    with pytest.raises(MemoryTooLarge) as error:
        memory.write("あ" * 2201)

    assert "2201" in str(error.value) and "2200" in str(error.value)
    assert memory.read() == "元の内容"


def test_write_leaves_no_temporary_files(memory, tmp_path):
    memory.write("一回目")
    memory.write("二回目")

    assert [p.name for p in (tmp_path / "sub").iterdir()] == ["memory.md"]


def test_delete_removes_the_file_and_reads_as_empty(tmp_path):
    memory = Memory(tmp_path / "projects" / "a" / "memory.md", limit=100)
    memory.write("好きな色は青")

    memory.delete()
    memory.delete()  # なくても落ちない

    assert memory.read() == "" and not (tmp_path / "projects" / "a" / "memory.md").exists()
