from poterie.progress import Progress


def test_nothing_is_reported_for_a_chat_that_is_not_working():
    assert Progress().get(1) is None


def test_text_grows_and_activity_is_shown_while_working():
    progress = Progress()
    progress.begin(1)
    progress.append(1, "こん")
    progress.append(1, "にちは")
    progress.set_activity(1, "shell：ls を実行中")

    assert progress.get(1) == {"text": "こんにちは", "activity": "shell：ls を実行中"}
    assert progress.get(2) is None


def test_text_can_be_cleared_for_the_next_turn():
    progress = Progress()
    progress.begin(1)
    progress.append(1, "前の周")

    progress.reset_text(1)

    assert progress.get(1) == {"text": "", "activity": ""}


def test_end_removes_the_progress_and_the_stop_request():
    progress = Progress()
    progress.begin(1)
    progress.request_stop(1)

    progress.end(1)
    progress.begin(1)

    assert not progress.stop_requested(1)


def test_stop_can_only_be_requested_for_a_working_chat():
    progress = Progress()
    progress.begin(1)

    assert progress.request_stop(1) is True
    assert progress.stop_requested(1)
    assert progress.request_stop(2) is False
    assert not progress.stop_requested(2)


def test_late_writes_after_the_end_are_ignored():
    progress = Progress()
    progress.begin(1)
    progress.end(1)

    progress.append(1, "遅れて届いた")

    assert progress.get(1) is None
