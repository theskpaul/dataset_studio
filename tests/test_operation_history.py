from app.operation_history import OperationHistory, UndoOperation


def test_history_is_lifo_and_bounded():
    history = OperationHistory(limit=2)
    values = []
    for value in (1, 2, 3):
        history.push(UndoOperation(str(value), lambda value=value: values.append(value)))
    assert history.next_description == "3"
    history.pop().undo()
    history.pop().undo()
    assert values == [3, 2]
    assert history.pop() is None


def test_peek_does_not_consume_operation():
    history = OperationHistory(limit=2)
    history.push(UndoOperation("test", lambda: None))
    assert history.peek().description == "test"
    assert history.next_description == "test"
