from mgx.baseline.windows import iter_windows


def test_tail_windows_follow_omniquery_range():
    items = list(range(7))
    windows = iter_windows(items, window_size=7, step=2)
    assert [start for start, _ in windows] == [0, 2, 4, 6]
    assert [len(window) for _, window in windows] == [7, 5, 3, 1]
    assert windows[1][1] == [2, 3, 4, 5, 6]
