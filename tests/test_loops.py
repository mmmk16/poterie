from poterie.loops import Repeats


def test_counts_how_many_times_the_same_call_came_in_a_row():
    repeats = Repeats()

    counts = [repeats.count("shell", {"command": "ls"}, "a.txt") for _ in range(3)]

    assert counts == [1, 2, 3]


def test_a_different_tool_argument_or_result_starts_over():
    repeats = Repeats()
    repeats.count("shell", {"command": "ls"}, "a.txt")

    assert repeats.count("shell", {"command": "ls"}, "a.txt b.txt") == 1  # 結果が変わった
    assert repeats.count("shell", {"command": "pwd"}, "a.txt b.txt") == 1  # 引数が違う
    assert repeats.count("read_file", {"command": "pwd"}, "a.txt b.txt") == 1  # 道具が違う
    assert repeats.count("read_file", {"command": "pwd"}, "a.txt b.txt") == 2
