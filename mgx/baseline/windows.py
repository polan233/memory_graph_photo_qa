def iter_windows(items: list, window_size: int, step: int) -> list[tuple[int, list]]:
    n = len(items)
    if n == 0 or window_size <= 0 or step <= 0:
        return []
    out = []
    for start in range(0, n, step):
        window = items[start:min(start + window_size, n)]
        if window:
            out.append((start, window))
    return out
